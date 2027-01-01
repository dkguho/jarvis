import json
from pathlib import Path


def _js_json(obj) -> str:
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def get_admin_routes_js(blueprint: dict, images: dict[str, str], map_config: dict | None = None) -> str:
    """কোনো বাড়তি প্যাকেজ (multer) ছাড়াই নিরাপদ ছবি আপলোড, PIN লক, অ্যালবাম ও ম্যাপ পিনের ব্যাকএন্ড।"""
    brand = blueprint.get("brand_name") or "My Website"
    tagline = blueprint.get("tagline") or ""
    is_bn = blueprint.get("language") == "bn"

    default_media = []
    for k, url in (images or {}).items():
        pretty = k.replace("_", " ").title()
        default_media.append({"slot": k, "label": pretty, "url": url})

    default_pins = []
    if isinstance(map_config, dict) and map_config.get("pins"):
        default_pins = map_config["pins"]
    elif isinstance(map_config, dict) and map_config.get("enabled"):
        default_pins = [
            {
                "name": map_config.get("highlight_name") or ("সিরাজগঞ্জ" if is_bn else "Featured Location"),
                "note": map_config.get("highlight_note") or ("বিশেষভাবে চিহ্নিত এলাকা" if is_bn else "Highlighted area"),
                "lat": float(map_config.get("highlight_lat") or 24.4534),
                "lng": float(map_config.get("highlight_lng") or 89.7007),
                "radius_km": float(map_config.get("radius_km") or 24),
                "is_primary": 1,
            }
        ]

    default_folders = [
        {
            "name": "প্রিয় মুহূর্ত" if is_bn else "Favorite Moments",
            "subtitle": "অ্যাডমিন প্যানেল থেকে নিজের ছবি যোগ করুন" if is_bn else "Add your own photos from Admin",
        },
        {
            "name": "ভ্রমণ ও গল্প" if is_bn else "Stories & Places",
            "subtitle": "বিশেষ দিনের সংগ্রহ" if is_bn else "Curated visual archive",
        },
    ]

    seed_cfg = {
        "brand_name": brand,
        "tagline": tagline,
        "media": default_media,
        "folders": default_folders,
        "pins": default_pins,
        "map_center": {
            "lat": float((map_config or {}).get("center_lat") or 23.8103),
            "lng": float((map_config or {}).get("center_lng") or 90.4125),
            "zoom": int((map_config or {}).get("zoom") or 7),
        },
    }

    return f'''const path = require("path");
const fs = require("fs");
const crypto = require("crypto");
const express = require("express");

const SEED_CFG = {_js_json(seed_cfg)};

function getAdminPin() {{
  const raw = String(process.env.JARVIS_ADMIN_PIN || "1234").trim();
  return raw || "1234";
}}

function requirePin(req, res, next) {{
  const provided = String(req.headers["x-admin-pin"] || (req.body && req.body.pin) || "").trim();
  if (provided !== getAdminPin()) {{
    return res.status(401).json({{ ok: false, error: "ভুল PIN দিয়েছেন। সঠিক ৪-ডিজিট PIN দিন।" }});
  }}
  return next();
}}

function saveBase64Image(dataUrl, filenameHint, uploadsDir) {{
  const match = String(dataUrl || "").match(/^data:image\\/(png|jpeg|jpg|webp|gif);base64,(.+)$/i);
  if (!match) {{
    throw new Error("সঠিক ছবি ফাইল (PNG, JPG বা WEBP) বেছে নিন।");
  }}
  const ext = match[1].toLowerCase() === "jpeg" ? "jpg" : match[1].toLowerCase();
  const buf = Buffer.from(match[2], "base64");
  if (buf.length > 14 * 1024 * 1024) {{
    throw new Error("ছবির সাইজ ১৪ MB-এর কম হতে হবে।");
  }}
  fs.mkdirSync(uploadsDir, {{ recursive: true }});
  const base = String(filenameHint || "photo")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 28) || "photo";
  const unique = crypto.randomBytes(4).toString("hex");
  const safeName = `${{base}}-${{Date.now()}}-${{unique}}.${{ext}}`;
  fs.writeFileSync(path.join(uploadsDir, safeName), buf);
  return `/uploads/${{safeName}}`;
}}

function registerAdminRoutes(app, db) {{
  const uploadsDir = path.join(__dirname, "..", "frontend", "public", "uploads");
  fs.mkdirSync(uploadsDir, {{ recursive: true }});

  // আপলোড করা ছবি সাথে সাথে লোড করার জন্য
  app.use("/uploads", express.static(uploadsDir));

  db.exec(`
    CREATE TABLE IF NOT EXISTS site_media (
      slot TEXT PRIMARY KEY,
      label TEXT NOT NULL,
      url TEXT NOT NULL,
      default_url TEXT NOT NULL,
      updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS site_settings (
      key TEXT PRIMARY KEY,
      value TEXT NOT NULL,
      updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS site_folders (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      subtitle TEXT DEFAULT '',
      created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS site_folder_photos (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      folder_id INTEGER NOT NULL,
      caption TEXT DEFAULT '',
      url TEXT NOT NULL,
      created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS site_map_pins (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      note TEXT DEFAULT '',
      lat REAL NOT NULL,
      lng REAL NOT NULL,
      radius_km REAL DEFAULT 20,
      is_primary INTEGER DEFAULT 0
    );
  `);

  // প্রথমবার ডিফল্ট স্লট, লেখা, ফোল্ডার ও ম্যাপ পিন সেট করা
  const insertMedia = db.prepare(
    "INSERT OR IGNORE INTO site_media (slot, label, url, default_url) VALUES (?, ?, ?, ?)"
  );
  for (const item of SEED_CFG.media || []) {{
    insertMedia.run(item.slot, item.label, item.url, item.url);
  }}

  const insertSetting = db.prepare("INSERT OR IGNORE INTO site_settings (key, value) VALUES (?, ?)");
  insertSetting.run("brand_name", SEED_CFG.brand_name || "");
  insertSetting.run("tagline", SEED_CFG.tagline || "");

  const folderCount = Number(db.prepare("SELECT COUNT(*) AS c FROM site_folders").get().c || 0);
  if (folderCount === 0) {{
    const insFolder = db.prepare("INSERT INTO site_folders (name, subtitle) VALUES (?, ?)");
    const insPhoto = db.prepare("INSERT INTO site_folder_photos (folder_id, caption, url) VALUES (?, ?, ?)");
    const seedImgs = (SEED_CFG.media || []).map((m) => m.url).filter(Boolean);
    (SEED_CFG.folders || []).forEach((f, idx) => {{
      const resF = insFolder.run(f.name, f.subtitle || "");
      const fid = Number(resF.lastInsertRowid);
      const start = idx * 2;
      seedImgs.slice(start, start + 3).forEach((u, pIdx) => {{
        insPhoto.run(fid, `${{f.name}} #${{pIdx + 1}}`, u);
      }});
    }});
  }}

  const pinCount = Number(db.prepare("SELECT COUNT(*) AS c FROM site_map_pins").get().c || 0);
  if (pinCount === 0 && (SEED_CFG.pins || []).length > 0) {{
    const insPin = db.prepare(
      "INSERT INTO site_map_pins (name, note, lat, lng, radius_km, is_primary) VALUES (?, ?, ?, ?, ?, ?)"
    );
    for (const p of SEED_CFG.pins) {{
      insPin.run(
        String(p.name || "Location"),
        String(p.note || ""),
        Number(p.lat || 23.8103),
        Number(p.lng || 90.4125),
        Number(p.radius_km || 20),
        p.is_primary ? 1 : 0
      );
    }}
  }}

  // পাবলিক কনফিগ: সব পেজ এখান থেকে লাইভ ছবি, লেখা, ফোল্ডার ও ম্যাপ পিন পায়
  app.get("/api/site-config", (req, res) => {{
    try {{
      const mediaRows = db.prepare("SELECT slot, label, url, default_url FROM site_media ORDER BY slot ASC").all();
      const mediaMap = {{}};
      for (const r of mediaRows) mediaMap[r.slot] = r.url;

      const settingRows = db.prepare("SELECT key, value FROM site_settings").all();
      const settings = {{}};
      for (const s of settingRows) settings[s.key] = s.value;

      const folders = db.prepare("SELECT id, name, subtitle FROM site_folders ORDER BY id ASC").all();
      const photos = db.prepare("SELECT id, folder_id, caption, url FROM site_folder_photos ORDER BY id DESC").all();
      const foldersWithPhotos = folders.map((f) => ({{
        ...f,
        photos: photos.filter((p) => Number(p.folder_id) === Number(f.id)),
      }}));

      const pins = db.prepare("SELECT id, name, note, lat, lng, radius_km, is_primary FROM site_map_pins ORDER BY is_primary DESC, id ASC").all();

      res.json({{
        ok: true,
        media: mediaMap,
        mediaList: mediaRows,
        settings,
        folders: foldersWithPhotos,
        pins,
        mapCenter: SEED_CFG.map_center,
      }});
    }} catch (err) {{
      console.error("[ADMIN CONFIG ERR]", err);
      res.status(500).json({{ ok: false, error: "সাইট কনফিগ লোড করা যায়নি।" }});
    }}
  }});

  // PIN যাচাই
  app.post("/api/admin/verify-pin", (req, res) => {{
    const provided = String((req.body && req.body.pin) || req.headers["x-admin-pin"] || "").trim();
    if (provided === getAdminPin()) {{
      return res.json({{ ok: true }});
    }}
    return res.status(401).json({{ ok: false, error: "PIN মেলেনি। আবার চেষ্টা করুন।" }});
  }});

  // নির্দিষ্ট স্লটের ছবি আপলোড ও বদলানো
  app.post("/api/admin/upload", requirePin, (req, res) => {{
    try {{
      const {{ slot, label, dataUrl, filename }} = req.body || {{}};
      const cleanSlot = String(slot || "").trim();
      if (!cleanSlot || !dataUrl) {{
        return res.status(400).json({{ ok: false, error: "ছবির স্লট এবং ফাইল দরকার।" }});
      }}
      const url = saveBase64Image(dataUrl, filename || cleanSlot, uploadsDir);
      const existing = db.prepare("SELECT slot FROM site_media WHERE slot = ?").get(cleanSlot);
      if (existing) {{
        db.prepare("UPDATE site_media SET url = ?, updated_at = CURRENT_TIMESTAMP WHERE slot = ?").run(url, cleanSlot);
      }} else {{
        db.prepare("INSERT INTO site_media (slot, label, url, default_url) VALUES (?, ?, ?, ?)").run(
          cleanSlot,
          String(label || cleanSlot),
          url,
          url
        );
      }}
      return res.json({{ ok: true, slot: cleanSlot, url }});
    }} catch (err) {{
      return res.status(400).json({{ ok: false, error: err.message || "ছবি আপলোড করা যায়নি।" }});
    }}
  }});

  // স্লটের ছবি ডিফল্ট অবস্থায় ফেরানো
  app.post("/api/admin/reset-media", requirePin, (req, res) => {{
    const cleanSlot = String((req.body && req.body.slot) || "").trim();
    const row = db.prepare("SELECT default_url FROM site_media WHERE slot = ?").get(cleanSlot);
    if (!row) return res.status(404).json({{ ok: false, error: "স্লট পাওয়া যায়নি।" }});
    db.prepare("UPDATE site_media SET url = default_url, updated_at = CURRENT_TIMESTAMP WHERE slot = ?").run(cleanSlot);
    return res.json({{ ok: true, slot: cleanSlot, url: row.default_url }});
  }});

  // সাইটের নাম ও ট্যাগলাইন আপডেট
  app.post("/api/admin/settings", requirePin, (req, res) => {{
    const updates = req.body && req.body.settings ? req.body.settings : req.body || {{}};
    const upsert = db.prepare(
      "INSERT INTO site_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP"
    );
    for (const [k, v] of Object.entries(updates)) {{
      if (k === "pin") continue;
      upsert.run(String(k), String(v ?? ""));
    }}
    return res.json({{ ok: true }});
  }});

  // নতুন ফোল্ডার তৈরি ও ডিলিট
  app.post("/api/admin/folders", requirePin, (req, res) => {{
    const name = String((req.body && req.body.name) || "").trim();
    const subtitle = String((req.body && req.body.subtitle) || "").trim();
    if (!name) return res.status(400).json({{ ok: false, error: "ফোল্ডারের নাম লিখুন।" }});
    const info = db.prepare("INSERT INTO site_folders (name, subtitle) VALUES (?, ?)").run(name, subtitle);
    return res.status(201).json({{ ok: true, id: Number(info.lastInsertRowid), name, subtitle }});
  }});

  app.delete("/api/admin/folders/:id", requirePin, (req, res) => {{
    const fid = Number(req.params.id);
    db.prepare("DELETE FROM site_folder_photos WHERE folder_id = ?").run(fid);
    db.prepare("DELETE FROM site_folders WHERE id = ?").run(fid);
    return res.json({{ ok: true }});
  }});

  // ফোল্ডারে নতুন ছবি আপলোড ও ডিলিট
  app.post("/api/admin/folders/:id/photos", requirePin, (req, res) => {{
    try {{
      const fid = Number(req.params.id);
      const {{ caption, dataUrl, filename }} = req.body || {{}};
      if (!dataUrl) return res.status(400).json({{ ok: false, error: "ছবি বেছে নিন।" }});
      const url = saveBase64Image(dataUrl, filename || `album-${{fid}}`, uploadsDir);
      const info = db.prepare("INSERT INTO site_folder_photos (folder_id, caption, url) VALUES (?, ?, ?)").run(
        fid,
        String(caption || "").trim(),
        url
      );
      return res.status(201).json({{ ok: true, id: Number(info.lastInsertRowid), url }});
    }} catch (err) {{
      return res.status(400).json({{ ok: false, error: err.message || "ছবি সেভ হয়নি।" }});
    }}
  }});

  app.delete("/api/admin/photos/:id", requirePin, (req, res) => {{
    db.prepare("DELETE FROM site_folder_photos WHERE id = ?").run(Number(req.params.id));
    return res.json({{ ok: true }});
  }});

  // ম্যাপের নতুন পিন যোগ ও ডিলিট
  app.post("/api/admin/pins", requirePin, (req, res) => {{
    const {{ name, note, lat, lng, radius_km, is_primary }} = req.body || {{}};
    const cleanName = String(name || "").trim();
    const numLat = Number(lat);
    const numLng = Number(lng);
    if (!cleanName || Number.isNaN(numLat) || Number.isNaN(numLng)) {{
      return res.status(400).json({{ ok: false, error: "জায়গার নাম, Lat এবং Lng সঠিকভাবে দিন।" }});
    }}
    const info = db.prepare(
      "INSERT INTO site_map_pins (name, note, lat, lng, radius_km, is_primary) VALUES (?, ?, ?, ?, ?, ?)"
    ).run(cleanName, String(note || "").trim(), numLat, numLng, Number(radius_km || 20), is_primary ? 1 : 0);
    return res.status(201).json({{ ok: true, id: Number(info.lastInsertRowid) }});
  }});

  app.delete("/api/admin/pins/:id", requirePin, (req, res) => {{
    db.prepare("DELETE FROM site_map_pins WHERE id = ?").run(Number(req.params.id));
    return res.json({{ ok: true }});
  }});
}}

module.exports = {{ registerAdminRoutes }};
'''


def get_site_image_jsx() -> str:
    """স্মার্ট ছবি কম্পোনেন্ট: অ্যাডমিন থেকে ছবি বদলালেই পুরো সাইটে সাথে সাথে নতুন ছবি দেখায়।"""
    return r'''"use client";

import { useEffect, useState } from "react";
import { SITE_IMAGES } from "@/lib/siteImages";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";

let _configPromise = null;
let _configCache = null;

export function resolveMediaUrl(url) {
  if (!url) return "";
  if (url.startsWith("/uploads/")) {
    return `${API_BASE}${url}`;
  }
  return url;
}

export function clearSiteConfigCache() {
  _configPromise = null;
  _configCache = null;
}

export async function fetchSiteConfig(force = false) {
  if (!force && _configCache) return _configCache;
  if (!force && _configPromise) return _configPromise;

  _configPromise = fetch(`${API_BASE}/api/site-config`, { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((data) => {
      if (data && data.ok) _configCache = data;
      return _configCache;
    })
    .catch(() => _configCache);

  return _configPromise;
}

export default function SiteImage({
  slot = "hero",
  fallback = "",
  alt = "",
  className = "h-full w-full object-cover",
}) {
  const defaultSrc = fallback || SITE_IMAGES[slot] || Object.values(SITE_IMAGES)[0] || "";
  const [src, setSrc] = useState(defaultSrc);

  useEffect(() => {
    let active = true;
    fetchSiteConfig().then((cfg) => {
      if (!active || !cfg || !cfg.media) return;
      if (cfg.media[slot]) {
        setSrc(cfg.media[slot]);
      }
    });
    return () => {
      active = false;
    };
  }, [slot]);

  const finalUrl = resolveMediaUrl(src || defaultSrc);

  return (
    <img
      src={finalUrl}
      alt={alt || slot}
      className={className}
      loading="lazy"
      onError={(e) => {
        const fb = resolveMediaUrl(defaultSrc);
        if (fb && e.currentTarget.src !== fb) {
          e.currentTarget.src = fb;
        }
      }}
    />
  );
}
'''


def get_interactive_map_jsx() -> str:
    """Next.js 16-এ নিরাপদ SSR-মুক্ত ম্যাপ র‍্যাপার (কখনো বিল্ড ক্র্যাশ করবে না)।"""
    return r'''"use client";

import dynamic from "next/dynamic";

const InteractiveMapClient = dynamic(() => import("./InteractiveMapClient"), {
  ssr: false,
  loading: () => (
    <div className="w-full min-h-[420px] rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-alt)] flex items-center justify-center text-sm text-[var(--color-muted)]">
      ম্যাপ লোড হচ্ছে...
    </div>
  ),
});

export default function InteractiveMap(props) {
  return <InteractiveMapClient {...props} />;
}
'''


def get_interactive_map_client_jsx() -> str:
    """আসল জুমযোগ্য Leaflet + OpenStreetMap ম্যাপ, হাইলাইট সার্কেল ও অ্যাডমিন পিনসহ।"""
    return r'''"use client";

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapPin, Compass } from "lucide-react";
import { fetchSiteConfig } from "./SiteImage";

export default function InteractiveMapClient({
  title = "",
  subtitle = "",
  centerLat = 23.8103,
  centerLng = 90.4125,
  zoom = 7,
  heightClass = "h-[460px] md:h-[540px]",
  pins: propPins = [],
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const [pins, setPins] = useState(propPins);
  const [activePin, setActivePin] = useState(propPins[0] || null);
  const [mapCenter, setMapCenter] = useState({ lat: centerLat, lng: centerLng, zoom });

  useEffect(() => {
    let alive = true;
    fetchSiteConfig().then((cfg) => {
      if (!alive || !cfg) return;
      if (Array.isArray(cfg.pins) && cfg.pins.length > 0) {
        setPins(cfg.pins);
        setActivePin(cfg.pins[0]);
      }
      if (cfg.mapCenter && cfg.mapCenter.lat && cfg.mapCenter.lng) {
        setMapCenter(cfg.mapCenter);
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!containerRef.current) return;
    if (mapRef.current) {
      mapRef.current.remove();
      mapRef.current = null;
    }

    const startLat = activePin ? Number(activePin.lat) : Number(mapCenter.lat);
    const startLng = activePin ? Number(activePin.lng) : Number(mapCenter.lng);

    const map = L.map(containerRef.current, {
      center: [startLat, startLng],
      zoom: Number(mapCenter.zoom || 7),
      scrollWheelZoom: false,
      zoomControl: true,
    });
    mapRef.current = map;

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      className: "jarvis-editorial-tiles",
      maxZoom: 18,
    }).addTo(map);

    const list = pins && pins.length > 0 ? pins : [
      { id: 1, name: "Featured Place", note: "", lat: startLat, lng: startLng, radius_km: 22, is_primary: 1 },
    ];

    list.forEach((pin) => {
      const lat = Number(pin.lat);
      const lng = Number(pin.lng);
      if (Number.isNaN(lat) || Number.isNaN(lng)) return;

      const isMain = Boolean(pin.is_primary);
      const radiusMeters = Math.max(5, Number(pin.radius_km || 20)) * 1000;

      L.circle([lat, lng], {
        radius: radiusMeters,
        color: isMain ? "#B45309" : "#0F766E",
        weight: isMain ? 2.5 : 1.5,
        fillColor: isMain ? "#D97706" : "#14B8A6",
        fillOpacity: isMain ? 0.24 : 0.14,
      }).addTo(map);

      const dotHtml = `
        <div style="position:relative;display:flex;align-items:center;justify-content:center;width:24px;height:24px;">
          <span style="position:absolute;inset:0;border-radius:9999px;background:${isMain ? "#B45309" : "#0F766E"};opacity:0.28;transform:scale(1.5);"></span>
          <span style="position:relative;width:12px;height:12px;border-radius:9999px;background:${isMain ? "#B45309" : "#0F766E"};border:2.5px solid #FFFFFF;box-shadow:0 2px 8px rgba(0,0,0,0.28);"></span>
        </div>`;

      const icon = L.divIcon({
        html: dotHtml,
        className: "jarvis-map-pin",
        iconSize: [24, 24],
        iconAnchor: [12, 12],
      });

      const marker = L.marker([lat, lng], { icon }).addTo(map);
      marker.bindPopup(
        `<div style="font-family:system-ui,sans-serif;min-width:150px;">
          <strong style="font-size:14px;color:#18181B;">${pin.name}</strong>
          ${pin.note ? `<p style="margin:4px 0 0;font-size:12px;color:#52525B;">${pin.note}</p>` : ""}
        </div>`
      );
      marker.on("click", () => setActivePin(pin));
      if (isMain) {
        marker.openPopup();
      }
    });

    return () => {
      if (mapRef.current) {
        mapRef.current.remove();
        mapRef.current = null;
      }
    };
  }, [pins, mapCenter]);

  const focusPin = (pin) => {
    setActivePin(pin);
    if (mapRef.current) {
      mapRef.current.flyTo([Number(pin.lat), Number(pin.lng)], Math.max(9, Number(mapCenter.zoom || 7) + 2), {
        duration: 1.0,
      });
    }
  };

  return (
    <div className="w-full space-y-5">
      <style>{`.jarvis-editorial-tiles { filter: saturate(0.78) contrast(1.04) brightness(1.01); }`}</style>

      {(title || subtitle || pins.length > 0) && (
        <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
          <div>
            {title && <h2 className="font-display text-3xl md:text-5xl font-semibold text-[var(--color-ink)]">{title}</h2>}
            {subtitle && <p className="mt-2 text-[var(--color-muted)] max-w-2xl">{subtitle}</p>}
          </div>

          {pins.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {pins.map((p) => {
                const selected = activePin && activePin.name === p.name;
                return (
                  <button
                    key={p.id || p.name}
                    type="button"
                    onClick={() => focusPin(p)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-4 py-2 text-sm border transition cursor-pointer ${
                      selected
                        ? "bg-[var(--color-accent)] text-[var(--color-accent-ink)] border-[var(--color-accent)]"
                        : "bg-[var(--color-surface)] text-[var(--color-ink)] border-[var(--color-border)] hover:border-[var(--color-accent)]"
                    }`}
                  >
                    <MapPin className="h-3.5 w-3.5" />
                    <span>{p.name}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}

      <div className="relative overflow-hidden rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] shadow-sm">
        <div ref={containerRef} className={`w-full ${heightClass} z-0`} />

        {activePin && (
          <div className="absolute bottom-4 left-4 right-4 md:right-auto md:max-w-sm z-[400] rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)]/95 backdrop-blur-md p-4 shadow-lg">
            <div className="flex items-start gap-3">
              <div className="mt-0.5 rounded-full bg-[var(--color-accent)]/12 p-2 text-[var(--color-accent)]">
                <Compass className="h-4 w-4" />
              </div>
              <div>
                <p className="font-display text-lg font-semibold text-[var(--color-ink)]">{activePin.name}</p>
                {activePin.note && <p className="mt-1 text-sm text-[var(--color-muted)]">{activePin.note}</p>}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
'''


def get_folder_gallery_jsx(is_bn: bool = False) -> str:
    """ক্লিকেবল ফাইল/ফোল্ডার স্টাইল ফটো অ্যালবাম (অ্যাডমিন প্যানেল থেকে নতুন ছবি যোগ করা যায়)।"""
    t_empty = "এই ফোল্ডারে এখনো কোনো ছবি নেই—অ্যাডমিন প্যানেল থেকে যোগ করুন।" if is_bn else "No photos in this folder yet — upload from Admin."
    t_manage = "নিজের ছবি যোগ করুন" if is_bn else "Manage Photos"
    t_photos = "টি ছবি" if is_bn else "photos"

    return f'''"use client";

import {{ useEffect, useState }} from "react";
import Link from "next/link";
import {{ AnimatePresence, motion }} from "motion/react";
import {{ Layers, Plus, X, ChevronLeft, ChevronRight }} from "lucide-react";
import {{ fetchSiteConfig, resolveMediaUrl }} from "./SiteImage";

export default function FolderGallery({{ title = "", subtitle = "" }}) {{
  const [folders, setFolders] = useState([]);
  const [openFolderId, setOpenFolderId] = useState(null);
  const [lightboxIdx, setLightboxIdx] = useState(-1);

  useEffect(() => {{
    let alive = true;
    fetchSiteConfig().then((cfg) => {{
      if (!alive || !cfg || !Array.isArray(cfg.folders)) return;
      setFolders(cfg.folders);
      if (cfg.folders.length > 0) {{
        setOpenFolderId(cfg.folders[0].id);
      }}
    }});
    return () => {{
      alive = false;
    }};
  }}, []);

  const currentFolder = folders.find((f) => f.id === openFolderId) || folders[0] || null;
  const activePhotos = currentFolder ? currentFolder.photos || [] : [];

  return (
    <div className="w-full space-y-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          {{title && <h2 className="font-display text-3xl md:text-5xl font-semibold text-[var(--color-ink)]">{{title}}</h2>}}
          {{subtitle && <p className="mt-2 text-[var(--color-muted)] max-w-2xl">{{subtitle}}</p>}}
        </div>
        <Link
          href="/admin"
          className="inline-flex items-center gap-2 self-start md:self-auto rounded-full border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] hover:border-[var(--color-accent)] transition"
        >
          <Plus className="h-4 w-4 text-[var(--color-accent)]" />
          <span>{t_manage}</span>
        </Link>
      </div>

      {{/* ফাইল-ফোল্ডার কার্ড সারি */}}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
        {{folders.map((folder) => {{
          const isSelected = currentFolder && currentFolder.id === folder.id;
          const preview = (folder.photos || []).slice(0, 3);
          return (
            <motion.button
              key={{folder.id}}
              type="button"
              whileTap={{{{ scale: 0.985 }}}}
              onClick={{() => setOpenFolderId(folder.id)}}
              className={{`group text-left rounded-3xl border p-5 transition cursor-pointer ${{
                isSelected
                  ? "border-[var(--color-accent)] bg-[var(--color-surface)] shadow-md"
                  : "border-[var(--color-border)] bg-[var(--color-surface-alt)]/70 hover:bg-[var(--color-surface)]"
              }}`}}
            >
              <div className="flex items-center justify-between mb-4">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--color-bg)] border border-[var(--color-border)] px-3 py-1 text-xs font-medium text-[var(--color-muted)]">
                  <Layers className="h-3.5 w-3.5 text-[var(--color-accent)]" />
                  <span>{{(folder.photos || []).length}} {t_photos}</span>
                </span>
                <span
                  className={{`h-2.5 w-2.5 rounded-full transition ${{
                    isSelected ? "bg-[var(--color-accent)]" : "bg-[var(--color-border)]"
                  }}`}}
                />
              </div>

              <div className="grid grid-cols-3 gap-2 h-24 mb-4">
                {{[0, 1, 2].map((slotIdx) => {{
                  const ph = preview[slotIdx];
                  return (
                    <div
                      key={{slotIdx}}
                      className="overflow-hidden rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)]"
                    >
                      {{ph ? (
                        <img
                          src={{resolveMediaUrl(ph.url)}}
                          alt={{ph.caption || folder.name}}
                          className="h-full w-full object-cover group-hover:scale-105 transition duration-500"
                        />
                      ) : (
                        <div className="h-full w-full bg-[var(--color-surface-alt)]" />
                      )}}
                    </div>
                  );
                }})}}
              </div>

              <h3 className="font-display text-xl font-semibold text-[var(--color-ink)]">{{folder.name}}</h3>
              {{folder.subtitle && <p className="mt-1 text-sm text-[var(--color-muted)] line-clamp-1">{{folder.subtitle}}</p>}}
            </motion.button>
          );
        }})}}
      </div>

      {{/* খোলা ফোল্ডারের ছবিগুলো */}}
      {{currentFolder && (
        <div className="rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5 md:p-7">
          <div className="flex items-center justify-between pb-5 mb-5 border-b border-[var(--color-border)]">
            <div>
              <h3 className="font-display text-2xl font-semibold text-[var(--color-ink)]">{{currentFolder.name}}</h3>
              {{currentFolder.subtitle && <p className="text-sm text-[var(--color-muted)] mt-0.5">{{currentFolder.subtitle}}</p>}}
            </div>
            <span className="text-sm text-[var(--color-muted)]">{{activePhotos.length}} {t_photos}</span>
          </div>

          {{activePhotos.length === 0 ? (
            <p className="py-12 text-center text-sm text-[var(--color-muted)]">{t_empty}</p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {{activePhotos.map((ph, idx) => (
                <button
                  key={{ph.id || idx}}
                  type="button"
                  onClick={{() => setLightboxIdx(idx)}}
                  className="group relative overflow-hidden rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-alt)] text-left cursor-pointer"
                >
                  <div className="aspect-[4/3] overflow-hidden">
                    <img
                      src={{resolveMediaUrl(ph.url)}}
                      alt={{ph.caption || currentFolder.name}}
                      className="h-full w-full object-cover group-hover:scale-105 transition duration-500"
                    />
                  </div>
                  {{ph.caption && (
                    <div className="px-4 py-3 bg-[var(--color-surface)] border-t border-[var(--color-border)]">
                      <p className="text-sm font-medium text-[var(--color-ink)] truncate">{{ph.caption}}</p>
                    </div>
                  )}}
                </button>
              ))}}
            </div>
          )}}
        </div>
      )}}

      {{/* ফুল-স্ক্রিন ছবি দেখার ভিউয়ার */}}
      <AnimatePresence>
        {{lightboxIdx >= 0 && activePhotos[lightboxIdx] && (
          <motion.div
            initial={{{{ opacity: 0 }}}}
            animate={{{{ opacity: 1 }}}}
            exit={{{{ opacity: 0 }}}}
            className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex items-center justify-center p-4"
            onClick={{() => setLightboxIdx(-1)}}
          >
            <div className="relative max-w-4xl w-full" onClick={{(e) => e.stopPropagation()}}>
              <button
                type="button"
                onClick={{() => setLightboxIdx(-1)}}
                className="absolute -top-12 right-0 rounded-full bg-white/15 p-2 text-white hover:bg-white/25 cursor-pointer"
              >
                <X className="h-5 w-5" />
              </button>
              <img
                src={{resolveMediaUrl(activePhotos[lightboxIdx].url)}}
                alt={{activePhotos[lightboxIdx].caption || "Photo"}}
                className="w-full max-h-[78vh] object-contain rounded-2xl bg-black/40"
              />
              <div className="mt-3 flex items-center justify-between text-white">
                <p className="text-sm">{{activePhotos[lightboxIdx].caption || currentFolder?.name}}</p>
                {{activePhotos.length > 1 && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={{() => setLightboxIdx((lightboxIdx - 1 + activePhotos.length) % activePhotos.length)}}
                      className="rounded-full bg-white/15 p-2 hover:bg-white/25 cursor-pointer"
                    >
                      <ChevronLeft className="h-5 w-5" />
                    </button>
                    <button
                      type="button"
                      onClick={{() => setLightboxIdx((lightboxIdx + 1) % activePhotos.length)}}
                      className="rounded-full bg-white/15 p-2 hover:bg-white/25 cursor-pointer"
                    >
                      <ChevronRight className="h-5 w-5" />
                    </button>
                  </div>
                )}}
              </div>
            </div>
          </motion.div>
        )}}
      </AnimatePresence>
    </div>
  );
}}
'''


def get_admin_page_jsx(is_bn: bool = False) -> str:
    """সব ওয়েবসাইটের সাথে অটো যুক্ত হওয়া ৪-ডিজিট PIN লক অ্যাডমিন প্যানেল (/admin)।"""
    txt = {
        "title": "অ্যাডমিন প্যানেল" if is_bn else "Site Admin Panel",
        "pin_title": "অ্যাডমিন প্যানেল খুলুন" if is_bn else "Unlock Site Admin",
        "pin_sub": "আপনার .env ফাইলে সেট করা ৪-ডিজিট PIN দিন (ডিফল্ট 1234)" if is_bn else "Enter your 4-digit PIN from .env (default 1234)",
        "pin_btn": "আনলক করুন" if is_bn else "Unlock",
        "back": "হোম পেজে ফিরুন" if is_bn else "Back to Site",
        "lock": "লক করুন" if is_bn else "Lock",
        "tab_photos": "সাইটের ছবি" if is_bn else "Site Photos",
        "tab_albums": "ফোল্ডার অ্যালবাম" if is_bn else "Folder Albums",
        "tab_settings": "লেখা ও ম্যাপ" if is_bn else "Text & Map",
        "upload_btn": "নতুন ছবি বেছে নিন" if is_bn else "Choose New Photo",
        "reset_btn": "আগেরটা ফিরিয়ে আনুন" if is_bn else "Reset Default",
        "saved": "সেভ হয়ে গেছে!" if is_bn else "Saved!",
        "new_folder": "নতুন ফোল্ডারের নাম" if is_bn else "New folder name",
        "add_folder": "ফোল্ডার বানান" if is_bn else "Create Folder",
        "caption_ph": "ছবির ক্যাপশন (ঐচ্ছিক)" if is_bn else "Photo caption (optional)",
        "add_photo": "এই ফোল্ডারে ছবি যোগ করুন" if is_bn else "Upload Photo to Folder",
        "brand_lbl": "সাইটের নাম / শিরোনাম" if is_bn else "Brand / Site Name",
        "tag_lbl": "ট্যাগলাইন" if is_bn else "Tagline",
        "save_text": "লেখা সেভ করুন" if is_bn else "Save Text",
        "map_heading": "ম্যাপের পিন ম্যানেজ করুন" if is_bn else "Manage Map Pins",
        "pin_name": "জায়গার নাম (যেমন সিরাজগঞ্জ)" if is_bn else "Place name (e.g. Sirajganj)",
        "pin_note": "ছোট নোট" if is_bn else "Short note",
        "add_pin": "ম্যাপে পিন যোগ করুন" if is_bn else "Add Map Pin",
    }

    return f'''"use client";

import {{ useEffect, useState }} from "react";
import Link from "next/link";
import {{
  ArrowLeft, Check, Layers, MapPin, Plus, RefreshCw,
  Settings, ShieldCheck, Trash2,
}} from "lucide-react";
import {{ clearSiteConfigCache, fetchSiteConfig, resolveMediaUrl }} from "@/components/SiteImage";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:5000";
const T = {_js_json(txt)};

function readFileAsDataUrl(file) {{
  return new Promise((resolve, reject) => {{
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("ফাইল পড়া যায়নি"));
    reader.readAsDataURL(file);
  }});
}}

export default function AdminPage() {{
  const [pin, setPin] = useState("");
  const [unlocked, setUnlocked] = useState(false);
  const [pinErr, setPinErr] = useState("");
  const [tab, setTab] = useState("photos");
  const [cfg, setCfg] = useState(null);
  const [toast, setToast] = useState("");
  const [busySlot, setBusySlot] = useState("");

  // ফোল্ডার ও সেটিংস স্টেট
  const [folderName, setFolderName] = useState("");
  const [folderSub, setFolderSub] = useState("");
  const [selectedFolder, setSelectedFolder] = useState(null);
  const [photoCaption, setPhotoCaption] = useState("");
  const [brandName, setBrandName] = useState("");
  const [tagline, setTagline] = useState("");

  // ম্যাপ পিন স্টেট
  const [pinName, setPinName] = useState("");
  const [pinNote, setPinNote] = useState("");
  const [pinLat, setPinLat] = useState("24.4534");
  const [pinLng, setPinLng] = useState("89.7007");

  const flash = (msg) => {{
    setToast(msg);
    setTimeout(() => setToast(""), 3000);
  }};

  const loadConfig = async () => {{
    clearSiteConfigCache();
    const data = await fetchSiteConfig(true);
    if (data) {{
      setCfg(data);
      setBrandName((data.settings && data.settings.brand_name) || "");
      setTagline((data.settings && data.settings.tagline) || "");
      if (!selectedFolder && data.folders && data.folders.length > 0) {{
        setSelectedFolder(data.folders[0].id);
      }}
    }}
  }};

  useEffect(() => {{
    const saved = typeof window !== "undefined" ? sessionStorage.getItem("jarvis_admin_pin") : "";
    if (saved) {{
      setPin(saved);
      setUnlocked(true);
      loadConfig();
    }}
  }}, []);

  const handleUnlock = async (e) => {{
    e.preventDefault();
    setPinErr("");
    try {{
      const r = await fetch(`${{API_BASE}}/api/admin/verify-pin`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ pin: pin.trim() }}),
      }});
      const d = await r.json();
      if (!r.ok || !d.ok) {{
        setPinErr(d.error || "PIN সঠিক নয়।");
        return;
      }}
      sessionStorage.setItem("jarvis_admin_pin", pin.trim());
      setUnlocked(true);
      await loadConfig();
    }} catch {{
      setPinErr("ব্যাকএন্ড সার্ভারের সাথে সংযোগ পাওয়া যায়নি।");
    }}
  }};

  const handleLock = () => {{
    sessionStorage.removeItem("jarvis_admin_pin");
    setUnlocked(false);
    setPin("");
  }};

  const handleSlotUpload = async (slot, label, file) => {{
    if (!file) return;
    setBusySlot(slot);
    try {{
      const dataUrl = await readFileAsDataUrl(file);
      const r = await fetch(`${{API_BASE}}/api/admin/upload`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
        body: JSON.stringify({{ slot, label, dataUrl, filename: file.name }}),
      }});
      const d = await r.json();
      if (!r.ok || !d.ok) throw new Error(d.error || "আপলোড ব্যর্থ");
      await loadConfig();
      flash(T.saved);
    }} catch (err) {{
      flash(err.message || "সমস্যা হয়েছে");
    }} finally {{
      setBusySlot("");
    }}
  }};

  const handleResetSlot = async (slot) => {{
    setBusySlot(slot);
    try {{
      await fetch(`${{API_BASE}}/api/admin/reset-media`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
        body: JSON.stringify({{ slot }}),
      }});
      await loadConfig();
      flash(T.saved);
    }} finally {{
      setBusySlot("");
    }}
  }};

  const handleCreateFolder = async (e) => {{
    e.preventDefault();
    if (!folderName.trim()) return;
    const r = await fetch(`${{API_BASE}}/api/admin/folders`, {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
      body: JSON.stringify({{ name: folderName.trim(), subtitle: folderSub.trim() }}),
    }});
    const d = await r.json();
    if (d.ok) {{
      setFolderName("");
      setFolderSub("");
      setSelectedFolder(d.id);
      await loadConfig();
      flash(T.saved);
    }}
  }};

  const handleFolderPhotoUpload = async (file) => {{
    if (!file || !selectedFolder) return;
    setBusySlot("folder");
    try {{
      const dataUrl = await readFileAsDataUrl(file);
      const r = await fetch(`${{API_BASE}}/api/admin/folders/${{selectedFolder}}/photos`, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
        body: JSON.stringify({{ caption: photoCaption, dataUrl, filename: file.name }}),
      }});
      const d = await r.json();
      if (!r.ok || !d.ok) throw new Error(d.error || "আপলোড ব্যর্থ");
      setPhotoCaption("");
      await loadConfig();
      flash(T.saved);
    }} catch (err) {{
      flash(err.message || "সমস্যা হয়েছে");
    }} finally {{
      setBusySlot("");
    }}
  }};

  const handleDeletePhoto = async (photoId) => {{
    await fetch(`${{API_BASE}}/api/admin/photos/${{photoId}}`, {{
      method: "DELETE",
      headers: {{ "x-admin-pin": pin }},
    }});
    await loadConfig();
    flash(T.saved);
  }};

  const handleSaveSettings = async (e) => {{
    e.preventDefault();
    await fetch(`${{API_BASE}}/api/admin/settings`, {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
      body: JSON.stringify({{ settings: {{ brand_name: brandName, tagline }} }}),
    }});
    await loadConfig();
    flash(T.saved);
  }};

  const handleAddPin = async (e) => {{
    e.preventDefault();
    if (!pinName.trim()) return;
    const r = await fetch(`${{API_BASE}}/api/admin/pins`, {{
      method: "POST",
      headers: {{ "Content-Type": "application/json", "x-admin-pin": pin }},
      body: JSON.stringify({{
        name: pinName.trim(),
        note: pinNote.trim(),
        lat: Number(pinLat),
        lng: Number(pinLng),
        radius_km: 22,
        is_primary: 1,
      }}),
    }});
    if (r.ok) {{
      setPinName("");
      setPinNote("");
      await loadConfig();
      flash(T.saved);
    }}
  }};

  const handleDeletePin = async (id) => {{
    await fetch(`${{API_BASE}}/api/admin/pins/${{id}}`, {{
      method: "DELETE",
      headers: {{ "x-admin-pin": pin }},
    }});
    await loadConfig();
    flash(T.saved);
  }};

  if (!unlocked) {{
    return (
      <main className="min-h-[75vh] flex items-center justify-center px-6 py-16">
        <div className="w-full max-w-md rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-8 shadow-sm">
          <div className="inline-flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--color-accent)]/12 text-[var(--color-accent)] mb-5">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <h1 className="font-display text-3xl font-semibold text-[var(--color-ink)]">{{T.pin_title}}</h1>
          <p className="mt-2 text-sm text-[var(--color-muted)]">{{T.pin_sub}}</p>

          <form onSubmit={{handleUnlock}} className="mt-6 space-y-4">
            <input
              type="password"
              inputMode="numeric"
              maxLength={{8}}
              value={{pin}}
              onChange={{(e) => setPin(e.target.value)}}
              placeholder="••••"
              className="w-full rounded-2xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-3.5 text-center text-2xl font-semibold text-[var(--color-ink)] focus:outline-none focus:border-[var(--color-accent)]"
              autoFocus
            />
            {{pinErr && <p className="text-sm text-red-600">{{pinErr}}</p>}}
            <button
              type="submit"
              className="w-full rounded-2xl bg-[var(--color-accent)] py-3.5 text-sm font-semibold text-[var(--color-accent-ink)] hover:opacity-90 transition cursor-pointer"
            >
              {{T.pin_btn}}
            </button>
          </form>

          <Link href="/" className="mt-6 inline-flex items-center gap-1.5 text-sm text-[var(--color-muted)] hover:text-[var(--color-ink)]">
            <ArrowLeft className="h-4 w-4" />
            <span>{{T.back}}</span>
          </Link>
        </div>
      </main>
    );
  }}

  const mediaList = (cfg && cfg.mediaList) || [];
  const folders = (cfg && cfg.folders) || [];
  const pins = (cfg && cfg.pins) || [];
  const activeFolderObj = folders.find((f) => f.id === selectedFolder) || folders[0] || null;

  return (
    <main className="mx-auto max-w-6xl px-6 py-12 space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-4 pb-6 border-b border-[var(--color-border)]">
        <div>
          <Link href="/" className="inline-flex items-center gap-1.5 text-sm text-[var(--color-muted)] hover:text-[var(--color-ink)] mb-2">
            <ArrowLeft className="h-4 w-4" />
            <span>{{T.back}}</span>
          </Link>
          <h1 className="font-display text-3xl md:text-4xl font-semibold text-[var(--color-ink)]">{{T.title}}</h1>
        </div>
        <div className="flex items-center gap-3">
          {{toast && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 border border-emerald-200 px-4 py-1.5 text-sm text-emerald-800">
              <Check className="h-4 w-4" />
              {{toast}}
            </span>
          )}}
          <button
            type="button"
            onClick={{handleLock}}
            className="rounded-full border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] hover:border-[var(--color-accent)] cursor-pointer"
          >
            {{T.lock}}
          </button>
        </div>
      </div>

      {{/* ট্যাব বাটন */}}
      <div className="flex flex-wrap gap-2">
        {{[
          ["photos", T.tab_photos, Settings],
          ["albums", T.tab_albums, Layers],
          ["settings", T.tab_settings, MapPin],
        ].map(([key, label, Icon]) => (
          <button
            key={{key}}
            type="button"
            onClick={{() => setTab(key)}}
            className={{`inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-sm font-medium border transition cursor-pointer ${{
              tab === key
                ? "bg-[var(--color-accent)] text-[var(--color-accent-ink)] border-[var(--color-accent)]"
                : "bg-[var(--color-surface)] text-[var(--color-ink)] border-[var(--color-border)]"
            }}`}}
          >
            <Icon className="h-4 w-4" />
            <span>{{label}}</span>
          </button>
        ))}}
      </div>

      {{/* ট্যাব ১: সাইটের ছবি বদলানো */}}
      {{tab === "photos" && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
          {{mediaList.map((item) => (
            <div key={{item.slot}} className="overflow-hidden rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] flex flex-col">
              <div className="aspect-[16/10] bg-[var(--color-surface-alt)] overflow-hidden">
                <img src={{resolveMediaUrl(item.url)}} alt={{item.label}} className="h-full w-full object-cover" />
              </div>
              <div className="p-5 flex-1 flex flex-col justify-between gap-4">
                <div>
                  <p className="text-xs font-medium text-[var(--color-muted)]">{{item.slot}}</p>
                  <h3 className="font-display text-lg font-semibold text-[var(--color-ink)]">{{item.label}}</h3>
                </div>
                <div className="flex items-center gap-2">
                  <label className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl bg-[var(--color-accent)] px-3 py-2.5 text-xs font-semibold text-[var(--color-accent-ink)] hover:opacity-90 cursor-pointer">
                    <Plus className="h-4 w-4" />
                    <span>{{busySlot === item.slot ? "..." : T.upload_btn}}</span>
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={{(e) => handleSlotUpload(item.slot, item.label, e.target.files?.[0])}}
                    />
                  </label>
                  <button
                    type="button"
                    onClick={{() => handleResetSlot(item.slot)}}
                    title={{T.reset_btn}}
                    className="rounded-xl border border-[var(--color-border)] p-2.5 text-[var(--color-muted)] hover:text-[var(--color-ink)] cursor-pointer"
                  >
                    <RefreshCw className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}}
        </div>
      )}}

      {{/* ট্যাব ২: ফোল্ডার ফটো অ্যালবাম */}}
      {{tab === "albums" && (
        <div className="space-y-6">
          <form onSubmit={{handleCreateFolder}} className="rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-5 flex flex-col sm:flex-row gap-3">
            <input
              value={{folderName}}
              onChange={{(e) => setFolderName(e.target.value)}}
              placeholder={{T.new_folder}}
              className="flex-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
            />
            <input
              value={{folderSub}}
              onChange={{(e) => setFolderSub(e.target.value)}}
              placeholder={{T.pin_note}}
              className="flex-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
            />
            <button type="submit" className="rounded-xl bg-[var(--color-accent)] px-5 py-2.5 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer">
              {{T.add_folder}}
            </button>
          </form>

          <div className="flex flex-wrap gap-2">
            {{folders.map((f) => (
              <button
                key={{f.id}}
                type="button"
                onClick={{() => setSelectedFolder(f.id)}}
                className={{`rounded-full px-4 py-2 text-sm border cursor-pointer ${{
                  activeFolderObj && activeFolderObj.id === f.id
                    ? "bg-[var(--color-ink)] text-[var(--color-bg)] border-[var(--color-ink)]"
                    : "bg-[var(--color-surface)] text-[var(--color-ink)] border-[var(--color-border)]"
                }}`}}
              >
                {{f.name}} ({{(f.photos || []).length}})
              </button>
            ))}}
          </div>

          {{activeFolderObj && (
            <div className="rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-6 space-y-5">
              <div className="flex flex-col sm:flex-row gap-3">
                <input
                  value={{photoCaption}}
                  onChange={{(e) => setPhotoCaption(e.target.value)}}
                  placeholder={{T.caption_ph}}
                  className="flex-1 rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
                />
                <label className="inline-flex items-center justify-center gap-2 rounded-xl bg-[var(--color-accent)] px-5 py-2.5 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer">
                  <Plus className="h-4 w-4" />
                  <span>{{busySlot === "folder" ? "..." : T.add_photo}}</span>
                  <input
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={{(e) => handleFolderPhotoUpload(e.target.files?.[0])}}
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
                {{(activeFolderObj.photos || []).map((ph) => (
                  <div key={{ph.id}} className="relative group overflow-hidden rounded-2xl border border-[var(--color-border)]">
                    <img src={{resolveMediaUrl(ph.url)}} alt={{ph.caption}} className="aspect-square w-full object-cover" />
                    <button
                      type="button"
                      onClick={{() => handleDeletePhoto(ph.id)}}
                      className="absolute top-2 right-2 rounded-full bg-black/65 p-1.5 text-white hover:bg-red-600 cursor-pointer"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                ))}}
              </div>
            </div>
          )}}
        </div>
      )}}

      {{/* ট্যাব ৩: লেখা ও ম্যাপ পিন */}}
      {{tab === "settings" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <form onSubmit={{handleSaveSettings}} className="rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-6 space-y-4">
            <h2 className="font-display text-2xl font-semibold text-[var(--color-ink)]">{{T.brand_lbl}}</h2>
            <div>
              <label className="text-xs font-medium text-[var(--color-muted)]">{{T.brand_lbl}}</label>
              <input
                value={{brandName}}
                onChange={{(e) => setBrandName(e.target.value)}}
                className="mt-1 w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
              />
            </div>
            <div>
              <label className="text-xs font-medium text-[var(--color-muted)]">{{T.tag_lbl}}</label>
              <input
                value={{tagline}}
                onChange={{(e) => setTagline(e.target.value)}}
                className="mt-1 w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
              />
            </div>
            <button type="submit" className="rounded-xl bg-[var(--color-accent)] px-5 py-2.5 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer">
              {{T.save_text}}
            </button>
          </form>

          <div className="rounded-3xl border border-[var(--color-border)] bg-[var(--color-surface)] p-6 space-y-4">
            <h2 className="font-display text-2xl font-semibold text-[var(--color-ink)]">{{T.map_heading}}</h2>
            <form onSubmit={{handleAddPin}} className="space-y-3">
              <input
                value={{pinName}}
                onChange={{(e) => setPinName(e.target.value)}}
                placeholder={{T.pin_name}}
                className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
              />
              <input
                value={{pinNote}}
                onChange={{(e) => setPinNote(e.target.value)}}
                placeholder={{T.pin_note}}
                className="w-full rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
              />
              <div className="grid grid-cols-2 gap-3">
                <input
                  value={{pinLat}}
                  onChange={{(e) => setPinLat(e.target.value)}}
                  placeholder="Lat (24.4534)"
                  className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
                />
                <input
                  value={{pinLng}}
                  onChange={{(e) => setPinLng(e.target.value)}}
                  placeholder="Lng (89.7007)"
                  className="rounded-xl border border-[var(--color-border)] bg-[var(--color-bg)] px-4 py-2.5 text-sm"
                />
              </div>
              <button type="submit" className="rounded-xl bg-[var(--color-accent)] px-5 py-2.5 text-sm font-semibold text-[var(--color-accent-ink)] cursor-pointer">
                {{T.add_pin}}
              </button>
            </form>

            <div className="pt-3 border-t border-[var(--color-border)] space-y-2">
              {{pins.map((p) => (
                <div key={{p.id}} className="flex items-center justify-between rounded-xl bg-[var(--color-bg)] px-3.5 py-2.5 text-sm">
                  <div>
                    <p className="font-medium text-[var(--color-ink)]">{{p.name}}</p>
                    <p className="text-xs text-[var(--color-muted)]">{{p.lat}}, {{p.lng}}</p>
                  </div>
                  <button
                    type="button"
                    onClick={{() => handleDeletePin(p.id)}}
                    className="rounded-lg p-1.5 text-[var(--color-muted)] hover:text-red-600 cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}}
            </div>
          </div>
        </div>
      )}}
    </main>
  );
}}
'''