import json


def _js_json(obj) -> str:
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def get_game_socket_js(blueprint: dict) -> str:
    """যেকোনো মাল্টিপ্লেয়ার গেমের জন্য প্রি-টেস্টেড Socket.IO রুম ও লাইভ সিঙ্ক ইঞ্জিন।"""
    brand = blueprint.get("brand_name") or "JARVIS Arena"
    return f'''const {{ Server }} = require("socket.io");

const ROOMS = new Map();
const GAME_TITLE = {_js_json(brand)};

function makeRoomCode() {{
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  let code = "";
  for (let i = 0; i < 4; i++) code += chars[Math.floor(Math.random() * chars.length)];
  return ROOMS.has(code) ? makeRoomCode() : code;
}}

function serializeRoom(room) {{
  return {{
    code: room.code,
    title: GAME_TITLE,
    hostId: room.hostId,
    status: room.status,
    players: room.players.map((p) => ({{
      id: p.id,
      name: p.name,
      ready: Boolean(p.ready),
      score: Number(p.score || 0),
      color: p.color,
    }})),
    gameState: room.gameState || null,
  }};
}}

const PALETTE = ["#1D4ED8", "#B45309", "#15803D", "#BE123C", "#7C3AED", "#0F766E"];

function registerGameSocket(httpServer, db) {{
  db.exec(`
    CREATE TABLE IF NOT EXISTS game_scores (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      player_name TEXT NOT NULL,
      score INTEGER NOT NULL DEFAULT 0,
      mode TEXT DEFAULT 'single',
      created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
  `);

  const io = new Server(httpServer, {{
    cors: {{ origin: "*", methods: ["GET", "POST"] }},
    transports: ["polling", "websocket"],
  }});

  io.on("connection", (socket) => {{
    socket.on("room:create", (payload, ack) => {{
      const name = String((payload && payload.playerName) || "Player 1").trim().slice(0, 20) || "Player 1";
      const code = makeRoomCode();
      const room = {{
        code,
        hostId: socket.id,
        status: "lobby",
        players: [{{ id: socket.id, name, ready: true, score: 0, color: PALETTE[0] }}],
        gameState: null,
      }};
      ROOMS.set(code, room);
      socket.join(code);
      socket.data.roomCode = code;
      const snap = serializeRoom(room);
      if (typeof ack === "function") ack({{ ok: true, code, room: snap, you: socket.id }});
      io.to(code).emit("room:update", snap);
    }});

    socket.on("room:join", (payload, ack) => {{
      const code = String((payload && payload.code) || "").trim().toUpperCase();
      const name = String((payload && payload.playerName) || "Player").trim().slice(0, 20) || "Player";
      const room = ROOMS.get(code);
      if (!room) {{
        if (typeof ack === "function") ack({{ ok: false, error: "এই রুম কোডটি পাওয়া যায়নি।" }});
        return;
      }}
      if (room.players.length >= 8) {{
        if (typeof ack === "function") ack({{ ok: false, error: "রুমটি পূর্ণ হয়ে গেছে।" }});
        return;
      }}
      if (!room.players.some((p) => p.id === socket.id)) {{
        const color = PALETTE[room.players.length % PALETTE.length];
        room.players.push({{ id: socket.id, name, ready: false, score: 0, color }});
      }}
      socket.join(code);
      socket.data.roomCode = code;
      const snap = serializeRoom(room);
      if (typeof ack === "function") ack({{ ok: true, code, room: snap, you: socket.id }});
      io.to(code).emit("room:update", snap);
    }});

    socket.on("room:ready", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      const pl = room.players.find((p) => p.id === socket.id);
      if (pl) pl.ready = !pl.ready;
      io.to(code).emit("room:update", serializeRoom(room));
    }});

    socket.on("room:start", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room || room.hostId !== socket.id) return;
      room.status = "playing";
      room.gameState = (payload && payload.initialState) || room.gameState || {{}};
      const snap = serializeRoom(room);
      io.to(code).emit("room:started", snap);
      io.to(code).emit("room:update", snap);
    }});

    socket.on("game:state", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      if (payload && payload.state !== undefined) {{
        room.gameState = payload.state;
        io.to(code).emit("game:state", {{ state: room.gameState, fromId: socket.id }});
      }}
    }});

    socket.on("game:score", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      const targetId = (payload && payload.playerId) || socket.id;
      const pl = room.players.find((p) => p.id === targetId);
      if (pl) {{
        if (typeof payload.delta === "number") pl.score += payload.delta;
        else if (typeof payload.score === "number") pl.score = payload.score;
      }}
      io.to(code).emit("room:update", serializeRoom(room));
    }});

    socket.on("game:action", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      const sender = room.players.find((p) => p.id === socket.id);
      io.to(code).emit("game:action", {{
        fromId: socket.id,
        fromName: sender ? sender.name : "Player",
        type: (payload && payload.type) || "move",
        data: (payload && payload.data) || {{}},
        ts: Date.now(),
      }});
    }});

    socket.on("game:chat", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      const sender = room.players.find((p) => p.id === socket.id);
      const text = String((payload && payload.text) || "").trim().slice(0, 160);
      if (!text) return;
      io.to(code).emit("game:chat", {{
        id: Date.now() + "-" + Math.random().toString(36).slice(2, 6),
        fromId: socket.id,
        fromName: sender ? sender.name : "Player",
        text,
      }});
    }});

    socket.on("game:rematch", (payload) => {{
      const code = String((payload && payload.code) || socket.data.roomCode || "").toUpperCase();
      const room = ROOMS.get(code);
      if (!room) return;
      room.status = "playing";
      room.players.forEach((p) => {{ p.score = 0; }});
      room.gameState = (payload && payload.initialState) || {{}};
      const snap = serializeRoom(room);
      io.to(code).emit("room:started", snap);
      io.to(code).emit("room:update", snap);
    }});

    socket.on("disconnect", () => {{
      const code = socket.data.roomCode;
      if (!code || !ROOMS.has(code)) return;
      const room = ROOMS.get(code);
      room.players = room.players.filter((p) => p.id !== socket.id);
      if (room.players.length === 0) {{
        ROOMS.delete(code);
        return;
      }}
      if (room.hostId === socket.id) {{
        room.hostId = room.players[0].id;
      }}
      io.to(code).emit("room:update", serializeRoom(room));
    }});
  }});

  return io;
}}

module.exports = {{ registerGameSocket }};
'''


def get_sound_fx_js() -> str:
    """কোনো অডিও ফাইল ছাড়াই ব্রাউজারে ঝকঝকে গেম সাউন্ড ইফেক্ট (ক্লিক, পয়েন্ট, হিট, জয়)।"""
    return r'''"use client";

class SoundFXEngine {
  constructor() {
    this.ctx = null;
    this.muted = false;
  }

  _ensure() {
    if (this.muted || typeof window === "undefined") return null;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!this.ctx) this.ctx = new AC();
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    return this.ctx;
  }

  _tone(freq, dur = 0.12, type = "sine", vol = 0.14, endFreq = null) {
    const ctx = this._ensure();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, now);
    if (endFreq) osc.frequency.exponentialRampToValueAtTime(endFreq, now + dur);
    gain.gain.setValueAtTime(vol, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + dur);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + dur + 0.01);
  }

  toggleMute() {
    this.muted = !this.muted;
    return this.muted;
  }

  click() { this._tone(520, 0.06, "triangle", 0.1, 680); }
  pop() { this._tone(340, 0.09, "sine", 0.14, 640); }
  point() {
    this._tone(587, 0.1, "triangle", 0.14);
    setTimeout(() => this._tone(880, 0.16, "triangle", 0.14), 75);
  }
  hit() { this._tone(160, 0.16, "sawtooth", 0.14, 65); }
  tick() { this._tone(820, 0.04, "square", 0.06); }
  win() {
    [523, 659, 784, 1046].forEach((f, i) => setTimeout(() => this._tone(f, 0.18, "triangle", 0.14), i * 95));
  }
  lose() {
    [340, 270, 190].forEach((f, i) => setTimeout(() => this._tone(f, 0.2, "sawtooth", 0.11), i * 115));
  }
}

export const SoundFX = new SoundFXEngine();
'''


def get_game_socket_client_js() -> str:
    """লোকালে সরাসরি Socket.IO আর Cloudflare টানেলে অটো একই লিংক দিয়ে কানেক্ট হয়।"""
    return r'''"use client";

import { io } from "socket.io-client";

let _socket = null;

export function getGameSocket() {
  if (typeof window === "undefined") return null;
  if (_socket) return _socket;

  const host = window.location.hostname;
  const isLocal = host === "localhost" || host === "127.0.0.1";
  const url = isLocal
    ? (process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000")
    : window.location.origin;

  _socket = io(url, {
    path: "/socket.io",
    transports: ["polling", "websocket"],
    reconnection: true,
    reconnectionAttempts: 10,
  });
  return _socket;
}
'''


def get_game_lobby_jsx(is_bn: bool = False) -> str:
    """৪-অক্ষরের রুম কোড, জয়েন, রেডি, শেয়ার লিংক ও ২য় ট্যাব টেস্টসহ মাল্টিপ্লেয়ার লবি।"""
    t = {
        "name_ph": "তোমার নাম লিখো" if is_bn else "Enter your name",
        "create": "নতুন রুম বানাও" if is_bn else "Create Room",
        "join": "রুমে জয়েন করো" if is_bn else "Join Room",
        "code_ph": "৪-অক্ষরের কোড" if is_bn else "4-letter code",
        "room_code": "রুম কোড" if is_bn else "Room Code",
        "copy_link": "বন্ধুকে পাঠানোর লিংক কপি" if is_bn else "Copy Invite Link",
        "copied": "কপি হয়েছে!" if is_bn else "Copied!",
        "test_tab": "২য় ট্যাব খুলে টেস্ট করো" if is_bn else "Open 2nd Test Tab",
        "players": "খেলোয়াড়রা" if is_bn else "Players",
        "ready": "রেডি আছি" if is_bn else "Ready",
        "waiting": "অপেক্ষায়" if is_bn else "Waiting",
        "start": "খেলা শুরু করো" if is_bn else "Start Game",
        "host_wait": "হোস্ট খেলা শুরু করার জন্য অপেক্ষা করো..." if is_bn else "Waiting for host to start...",
        "host": "হোস্ট" if is_bn else "Host",
    }

    return f'''"use client";

import {{ useEffect, useState }} from "react";
import {{ Check, ExternalLink, Link2, Play, Sparkles, Users }} from "lucide-react";
import {{ getGameSocket }} from "@/lib/gameSocket";
import {{ SoundFX }} from "@/lib/soundFx";

const T = {_js_json(t)};

export function GameLobby({{
  title = "Multiplayer Arena",
  subtitle = "",
  room = null,
  playerId = "",
  onRoomChange,
  onStartGame,
}}) {{
  const [name, setName] = useState("");
  const [joinCode, setJoinCode] = useState("");
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {{
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const preset = params.get("room");
    if (preset) setJoinCode(preset.toUpperCase());
  }}, []);

  const createRoom = (e) => {{
    e.preventDefault();
    setErr("");
    SoundFX.click();
    const sock = getGameSocket();
    if (!sock) return;
    sock.emit("room:create", {{ playerName: name.trim() || "Player 1" }}, (res) => {{
      if (res && res.ok) {{
        onRoomChange && onRoomChange(res.room, res.you);
      }} else {{
        setErr((res && res.error) || "রুম তৈরি হয়নি।");
      }}
    }});
  }};

  const joinRoom = (e) => {{
    e.preventDefault();
    setErr("");
    SoundFX.click();
    const sock = getGameSocket();
    if (!sock) return;
    if (!joinCode.trim()) {{
      setErr("রুম কোড দাও।");
      return;
    }}
    sock.emit("room:join", {{ code: joinCode.trim().toUpperCase(), playerName: name.trim() || "Player 2" }}, (res) => {{
      if (res && res.ok) {{
        onRoomChange && onRoomChange(res.room, res.you);
      }} else {{
        setErr((res && res.error) || "জয়েন করা যায়নি।");
      }}
    }});
  }};

  const toggleReady = () => {{
    SoundFX.click();
    const sock = getGameSocket();
    if (sock && room) sock.emit("room:ready", {{ code: room.code }});
  }};

  const copyInvite = () => {{
    if (!room || typeof window === "undefined") return;
    const url = `${{window.location.origin}}/?room=${{room.code}}`;
    navigator.clipboard?.writeText(url).catch(() => {{}});
    setCopied(true);
    SoundFX.pop();
    setTimeout(() => setCopied(false), 2200);
  }};

  const openSecondTab = () => {{
    if (!room || typeof window === "undefined") return;
    window.open(`${{window.location.origin}}/?room=${{room.code}}`, "_blank");
  }};

  if (!room) {{
    return (
      <div className="min-h-screen flex items-center justify-center p-6">
        <div className="w-full max-w-xl rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-8 shadow-sm space-y-6">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--color-surface-alt)] border border-[var(--color-border)] px-3 py-1 text-xs font-semibold text-[var(--color-accent)]">
              <Sparkles className="h-3.5 w-3.5" />
              Live Multiplayer
            </span>
            <h1 className="mt-3 font-display text-4xl font-bold text-[var(--color-ink)]">{{title}}</h1>
            {{subtitle && <p className="mt-2 text-sm text-[var(--color-muted)]">{{subtitle}}</p>}}
          </div>

          <div className="space-y-4">
            <input
              value={{name}}
              onChange={{(e) => setName(e.target.value)}}
              placeholder={{T.name_ph}}
              className="w-full rounded-2xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-3 text-sm font-medium text-[var(--color-ink)] focus:outline-none focus:border-[var(--color-accent)]"
            />

            <button
              type="button"
              onClick={{createRoom}}
              className="studio-btn w-full rounded-2xl bg-[var(--color-accent)] py-3.5 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer"
            >
              {{T.create}}
            </button>

            <form onSubmit={{joinRoom}} className="pt-4 border-t border-[var(--color-border)] flex gap-2.5">
              <input
                value={{joinCode}}
                onChange={{(e) => setJoinCode(e.target.value.toUpperCase())}}
                maxLength={{6}}
                placeholder={{T.code_ph}}
                className="flex-1 rounded-2xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-3 text-sm font-semibold uppercase text-[var(--color-ink)]"
              />
              <button
                type="submit"
                className="studio-btn rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-alt)] px-5 py-3 text-sm font-semibold text-[var(--color-ink)] cursor-pointer"
              >
                {{T.join}}
              </button>
            </form>

            {{err && <p className="text-sm text-red-600">{{err}}</p>}}
          </div>
        </div>
      </div>
    );
  }}

  const isHost = room.hostId === playerId;
  const me = (room.players || []).find((p) => p.id === playerId);

  return (
    <div className="min-h-screen flex items-center justify-center p-6">
      <div className="w-full max-w-2xl rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-8 shadow-sm space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-[var(--color-border)]">
          <div>
            <p className="text-xs font-semibold text-[var(--color-muted)]">{{T.room_code}}</p>
            <p className="font-display text-4xl font-bold text-[var(--color-accent)]">{{room.code}}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={{copyInvite}}
              className="studio-btn inline-flex items-center gap-1.5 rounded-full border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2 text-xs font-semibold text-[var(--color-ink)] cursor-pointer"
            >
              {{copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Link2 className="h-3.5 w-3.5" />}}
              <span>{{copied ? T.copied : T.copy_link}}</span>
            </button>
            <button
              type="button"
              onClick={{openSecondTab}}
              className="studio-btn inline-flex items-center gap-1.5 rounded-full border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2 text-xs font-semibold text-[var(--color-ink)] cursor-pointer"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span>{{T.test_tab}}</span>
            </button>
          </div>
        </div>

        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-[var(--color-ink)]">
            <Users className="h-4 w-4 text-[var(--color-accent)]" />
            <span>{{T.players}} ({{(room.players || []).length}})</span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {{(room.players || []).map((p) => (
              <div key={{p.id}} className="flex items-center justify-between rounded-2xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-3">
                <div className="flex items-center gap-2.5">
                  <span className="h-3 w-3 rounded-full" style={{{{ backgroundColor: p.color || "#1D4ED8" }}}} />
                  <span className="text-sm font-semibold text-[var(--color-ink)]">{{p.name}}</span>
                  {{p.id === room.hostId && (
                    <span className="rounded-full bg-[var(--color-accent)]/12 px-2 py-0.5 text-[11px] font-semibold text-[var(--color-accent)]">
                      {{T.host}}
                    </span>
                  )}}
                </div>
                <span className={{`text-xs font-semibold ${{p.ready ? "text-emerald-700" : "text-[var(--color-muted)]"}}`}}>
                  {{p.ready ? T.ready : T.waiting}}
                </span>
              </div>
            ))}}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-[var(--color-border)]">
          <button
            type="button"
            onClick={{toggleReady}}
            className="studio-btn rounded-full border border-[var(--color-border)] bg-[var(--color-surface-alt)] px-5 py-2.5 text-sm font-semibold text-[var(--color-ink)] cursor-pointer"
          >
            {{me && me.ready ? "✓ " + T.ready : T.ready}}
          </button>

          {{isHost ? (
            <button
              type="button"
              onClick={{() => {{ SoundFX.pop(); onStartGame && onStartGame(); }}}}
              className="studio-btn inline-flex items-center gap-2 rounded-full bg-[var(--color-accent)] px-6 py-3 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer"
            >
              <Play className="h-4 w-4 fill-current" />
              <span>{{T.start}}</span>
            </button>
          ) : (
            <p className="text-sm text-[var(--color-muted)]">{{T.host_wait}}</p>
          )}}
        </div>
      </div>
    </div>
  );
}}

export default GameLobby;
'''


def get_three_stage_jsx() -> str:
    """Next.js 16 SSR-মুক্ত নিরাপদ Three.js 3D স্টেজ র‍্যাপার।"""
    return r'''"use client";

import dynamic from "next/dynamic";

const ThreeStageClient = dynamic(() => import("./ThreeStageClient"), {
  ssr: false,
  loading: () => (
    <div className="w-full h-full min-h-[480px] rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface-alt)] flex items-center justify-center text-sm text-[var(--color-muted)]">
      3D গেম লোড হচ্ছে...
    </div>
  ),
});

export function ThreeStage(props) {
  return <ThreeStageClient {...props} />;
}

export default ThreeStage;
'''


def get_three_stage_client_jsx() -> str:
    """স্টুডিও লাইটিং, সফট শ্যাডো, ফগ + বিল্ট-ইন পার্টিকেল, ক্যামেরা শেক, হিট-স্টপ, ফলো ক্যামেরা ও লো-পলি হেল্পার।"""
    return r"""
"use client";

import { useEffect, useRef } from "react";
import * as THREE from "three";

function createGridTexture(bgHex = "#e2e8f0", lineHex = "#cbd5e1", repeat = 20) {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  ctx.fillStyle = bgHex;
  ctx.fillRect(0, 0, 256, 256);
  ctx.strokeStyle = lineHex;
  ctx.lineWidth = 4;
  ctx.strokeRect(2, 2, 252, 252);
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(128, 0); ctx.lineTo(128, 256);
  ctx.moveTo(0, 128); ctx.lineTo(256, 128);
  ctx.stroke();
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(repeat, repeat);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function createRoadTexture(repeatY = 18) {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#334155";
  ctx.fillRect(0, 0, 256, 256);
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(10, 0, 8, 256);
  ctx.fillRect(238, 0, 8, 256);
  ctx.fillStyle = "#fbbf24";
  ctx.fillRect(123, 20, 10, 96);
  ctx.fillRect(123, 152, 10, 96);
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(1, repeatY);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function createLowPolyMat(color, roughness = 0.65, metalness = 0.1, emissiveHex = null, emissiveIntensity = 0.8) {
  const cfg = { color, roughness, metalness, flatShading: true };
  if (emissiveHex !== null && emissiveHex !== undefined) {
    cfg.emissive = new THREE.Color(emissiveHex);
    cfg.emissiveIntensity = emissiveIntensity;
  }
  return new THREE.MeshStandardMaterial(cfg);
}

export default function ThreeStageClient({
  onSetup,
  onFrame,
  skyColor = "#dbeafe",
  fogDensity = 0.012,
  sunColor = "#fffbeb",
  className = "w-full h-full min-h-[520px]",
}) {
  const hostRef = useRef(null);
  const setupRef = useRef(onSetup);
  const frameRef = useRef(onFrame);

  useEffect(() => { setupRef.current = onSetup; }, [onSetup]);
  useEffect(() => { frameRef.current = onFrame; }, [onFrame]);

  useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || 560;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(skyColor);
    if (fogDensity > 0) {
      scene.fog = new THREE.FogExp2(skyColor, fogDensity);
    }

    const camera = new THREE.PerspectiveCamera(58, width / height, 0.1, 400);
    camera.position.set(0, 7, 13);
    camera.lookAt(0, 0, 0);

    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.1;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    // স্টুডিও ৩-পয়েন্ট লাইটিং (নরম ছায়া + ওয়ার্ম কী + কুল ফিল)
    const hemi = new THREE.HemisphereLight(0xffffff, 0x94a3b8, 0.95);
    scene.add(hemi);

    const sun = new THREE.DirectionalLight(new THREE.Color(sunColor), 1.45);
    sun.position.set(16, 28, 18);
    sun.castShadow = true;
    sun.shadow.mapSize.width = 2048;
    sun.shadow.mapSize.height = 2048;
    sun.shadow.camera.near = 1;
    sun.shadow.camera.far = 130;
    const d = 34;
    sun.shadow.camera.left = -d;
    sun.shadow.camera.right = d;
    sun.shadow.camera.top = d;
    sun.shadow.camera.bottom = -d;
    sun.shadow.bias = -0.0005;
    scene.add(sun);

    const rim = new THREE.DirectionalLight(0x93c5fd, 0.48);
    rim.position.set(-14, 10, -16);
    scene.add(rim);

    // বিল্ট-ইন গেম জুস স্টেট (ক্যামেরা শেক, হিট-স্টপ, পার্টিকেল বার্স্ট)
    let shakePower = 0;
    let shakeDur = 0.2;
    let shakeLeft = 0;
    let hitStopLeft = 0;
    const particles = [];
    const particleGeo = new THREE.BoxGeometry(0.18, 0.18, 0.18);
    const tmpTarget = new THREE.Vector3();

    const triggerShake = (intensity = 0.35, duration = 0.22) => {
      shakePower = Math.max(shakePower, Number(intensity) || 0.3);
      shakeDur = Math.max(0.06, Number(duration) || 0.2);
      shakeLeft = Math.max(shakeLeft, shakeDur);
    };

    const hitStop = (seconds = 0.05) => {
      hitStopLeft = Math.max(hitStopLeft, Math.min(0.18, Number(seconds) || 0.05));
    };

    const spawnBurst = (x = 0, y = 0.5, z = 0, color = 0xfbbf24, count = 12, spread = 4.5) => {
      const safeCount = Math.min(24, Math.max(3, Number(count) || 10));
      for (let i = 0; i < safeCount; i++) {
        if (particles.length >= 180) {
          const old = particles.shift();
          if (old) {
            scene.remove(old.mesh);
            old.mesh.material.dispose();
          }
        }
        const mat = new THREE.MeshStandardMaterial({
          color,
          emissive: new THREE.Color(color),
          emissiveIntensity: 0.45,
          roughness: 0.4,
          flatShading: true,
        });
        const mesh = new THREE.Mesh(particleGeo, mat);
        mesh.position.set(x, y, z);
        scene.add(mesh);
        particles.push({
          mesh,
          vx: (Math.random() - 0.5) * spread * 2,
          vy: (Math.random() * 0.8 + 0.35) * spread,
          vz: (Math.random() - 0.5) * spread * 2,
          life: 0.45 + Math.random() * 0.35,
          maxLife: 0.8,
        });
      }
    };

    const smoothFollow = (targetPos, offset = { x: 0, y: 6.5, z: 11 }, dt = 0.016, speed = 6.5, lookOffsetY = 1.0) => {
      if (!targetPos) return;
      const desiredX = targetPos.x + (offset.x ?? 0);
      const desiredY = targetPos.y + (offset.y ?? 6.5);
      const desiredZ = targetPos.z + (offset.z ?? 11);
      const alpha = 1 - Math.exp(-Math.max(1, speed) * Math.max(0.001, dt));
      camera.position.x += (desiredX - camera.position.x) * alpha;
      camera.position.y += (desiredY - camera.position.y) * alpha;
      camera.position.z += (desiredZ - camera.position.z) * alpha;
      tmpTarget.set(targetPos.x, targetPos.y + lookOffsetY, targetPos.z);
      camera.lookAt(tmpTarget);
    };

    const setDynamicFov = (targetFov = 60, dt = 0.016, speed = 6) => {
      const clamped = Math.max(42, Math.min(82, Number(targetFov) || 58));
      const alpha = 1 - Math.exp(-speed * Math.max(0.001, dt));
      if (Math.abs(camera.fov - clamped) > 0.05) {
        camera.fov += (clamped - camera.fov) * alpha;
        camera.updateProjectionMatrix();
      }
    };

    const helpers = {
      createGridTexture,
      createRoadTexture,
      createLowPolyMat,
      spawnBurst,
      triggerShake,
      hitStop,
      smoothFollow,
      setDynamicFov,
      sun,
      hemi,
      rim,
    };

    const keys = {};
    const pointer = { x: 0, y: 0, down: false };

    const onKeyDown = (e) => {
      keys[e.code] = true;
      keys[e.key.toLowerCase()] = true;
      if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Space"].includes(e.code)) {
        if (document.activeElement && ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
        e.preventDefault();
      }
    };
    const onKeyUp = (e) => {
      keys[e.code] = false;
      keys[e.key.toLowerCase()] = false;
    };
    const onPointerMove = (e) => {
      const r = renderer.domElement.getBoundingClientRect();
      pointer.x = ((e.clientX - r.left) / r.width) * 2 - 1;
      pointer.y = -((e.clientY - r.top) / r.height) * 2 + 1;
    };
    const onPointerDown = () => { pointer.down = true; };
    const onPointerUp = () => { pointer.down = false; };

    window.addEventListener("keydown", onKeyDown, { passive: false });
    window.addEventListener("keyup", onKeyUp);
    renderer.domElement.addEventListener("pointermove", onPointerMove);
    renderer.domElement.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("pointerup", onPointerUp);

    let userCleanup = null;
    try {
      if (typeof setupRef.current === "function") {
        userCleanup = setupRef.current({
          THREE,
          scene,
          camera,
          renderer,
          canvas: renderer.domElement,
          keys,
          pointer,
          helpers,
        });
      }
    } catch (err) {
      console.error("[ThreeStage setup err]", err);
    }

    const onResize = () => {
      if (!container) return;
      const w = container.clientWidth || window.innerWidth;
      const h = container.clientHeight || 560;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);

    const clock = new THREE.Clock();
    let rafId = 0;
    let alive = true;

    const loop = () => {
      if (!alive) return;
      rafId = requestAnimationFrame(loop);
      const rawDt = Math.min(clock.getDelta(), 0.05);
      if (hitStopLeft > 0) {
        hitStopLeft = Math.max(0, hitStopLeft - rawDt);
      }
      const dt = hitStopLeft > 0 ? 0 : rawDt;
      const elapsed = clock.elapsedTime;

      try {
        if (typeof frameRef.current === "function") {
          frameRef.current({ dt, rawDt, elapsed, keys, pointer, THREE, scene, camera, renderer, helpers });
        }
      } catch (err) {
        console.error("[ThreeStage frame err]", err);
      }

      // পার্টিকেল অটো-আপডেট ও ক্লিনআপ
      for (let i = particles.length - 1; i >= 0; i--) {
        const p = particles[i];
        p.life -= rawDt;
        if (p.life <= 0) {
          scene.remove(p.mesh);
          p.mesh.material.dispose();
          particles.splice(i, 1);
          continue;
        }
        p.vy -= 12 * rawDt;
        p.mesh.position.x += p.vx * rawDt;
        p.mesh.position.y = Math.max(0.08, p.mesh.position.y + p.vy * rawDt);
        p.mesh.position.z += p.vz * rawDt;
        p.mesh.rotation.x += 5 * rawDt;
        p.mesh.rotation.y += 4 * rawDt;
        const sc = Math.max(0.05, p.life / p.maxLife);
        p.mesh.scale.setScalar(sc);
      }

      // অস্থায়ী ক্যামেরা শেক (রেন্ডারের পর মূল পজিশন ঠিক রাখা হয়)
      let sx = 0;
      let sy = 0;
      if (shakeLeft > 0) {
        shakeLeft = Math.max(0, shakeLeft - rawDt);
        const mag = shakePower * (shakeLeft / Math.max(0.01, shakeDur));
        sx = (Math.random() - 0.5) * mag;
        sy = (Math.random() - 0.5) * mag;
        camera.position.x += sx;
        camera.position.y += sy;
        if (shakeLeft === 0) shakePower = 0;
      }

      renderer.render(scene, camera);

      if (sx !== 0 || sy !== 0) {
        camera.position.x -= sx;
        camera.position.y -= sy;
      }
    };
    loop();

    return () => {
      alive = false;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      window.removeEventListener("pointerup", onPointerUp);
      renderer.domElement.removeEventListener("pointermove", onPointerMove);
      renderer.domElement.removeEventListener("pointerdown", onPointerDown);
      particles.forEach((p) => {
        scene.remove(p.mesh);
        p.mesh.material.dispose();
      });
      particleGeo.dispose();
      if (typeof userCleanup === "function") {
        try { userCleanup(); } catch {}
      }
      renderer.dispose();
    };
  }, [skyColor, fogDensity, sunColor]);

  return <div ref={hostRef} className={`relative overflow-hidden select-none ${className}`} />;
}

""".lstrip()
