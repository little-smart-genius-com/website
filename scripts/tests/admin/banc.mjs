// Serveur local : le site, admin.html et le service, sans reseau ni secret.  node banc.mjs [port]
import http from "node:http";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { RACINE, lireFichier, fauxFetch } from "./faux_github.mjs";
import { chargerService, appeler } from "./service.mjs";

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".xml": "application/xml", ".svg": "image/svg+xml", ".webp": "image/webp", ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon" };

export async function demarrer({ service = path.join(RACINE, "workers/admin-api/index.js"), port = 0, page = null, imagesEnLigne = false } = {}) {
    const motDePasse = process.env.BANC_MDP || randomBytes(9).toString("hex");
    const s = await chargerService(service);
    const etat = { journal: { ecritures: [], appels: [] }, panne: null, motDePasse };
    const srv = http.createServer(async (req, res) => {
        const u = new URL(req.url, "http://localhost");
        const base = `http://localhost:${srv.address().port}`;
        try {
            if (u.pathname.startsWith("/__gh/")) { // API publique de GitHub, lue par la page
                const r = await fauxFetch({})("https://api.github.com/repos/a/b/" + req.url.slice(6));
                res.writeHead(r.status, { "Content-Type": "application/json" }); return res.end(await r.text());
            }
            if (u.pathname === "/__api") {
                const morceaux = []; for await (const c of req) morceaux.push(c);
                const corps = Buffer.concat(morceaux);
                const r = etat.panne?.service ? new Response("panne", { status: 503 }) : await appeler(s, new Request(base + req.url, { method: req.method, headers: req.headers, body: corps.length ? corps : undefined }), motDePasse, { journal: etat.journal });
                res.writeHead(r.status, { "Content-Type": "application/json" }); return res.end(await r.text());
            }
            let p = decodeURIComponent(u.pathname.replace(/^\/__raw/, "")).slice(1) || "index.html";
            if (p.endsWith("/")) p += "index.html";
            if (page && p === "admin.html") p = page;
            let buf = lireFichier(p);
            if (!buf && imagesEnLigne && /^(images|instagram)\//.test(p)) {
                const r = await fetch("https://littlesmartgenius.com/" + p.split("/").map(encodeURIComponent).join("/"));
                if (r.ok) buf = Buffer.from(await r.arrayBuffer());
            }
            if (!buf) { res.writeHead(404); return res.end("absent"); }
            if (/\.(html|js)$/.test(p)) buf = Buffer.from(buf.toString("utf8")
                .replaceAll("https://admin-api.littlesmartgenius.com", base + "/__api")
                .replace('"https://api.github.com/repos/" + DEPOT', JSON.stringify(base + "/__gh"))
                .replace('"https://raw.githubusercontent.com/" + DEPOT + "/main/"', JSON.stringify(base + "/__raw/")));
            res.writeHead(200, { "Content-Type": TYPES[path.extname(p)] || "application/octet-stream" }); res.end(buf);
        } catch (e) { res.writeHead(500); res.end(String(e)); }
    });
    await new Promise(ok => srv.listen(port, "127.0.0.1", ok));
    return { etat, url: `http://localhost:${srv.address().port}`, arreter: () => { srv.closeAllConnections(); srv.close(); } };
}

// ── Chrome sans fenetre, pilote par le protocole DevTools ───
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome"].find(c => c && existsSync(c));
export const chromePresent = !!CHROME;
export async function navigateur() {
    const profil = mkdtempSync(path.join(tmpdir(), "banc-lsg-"));
    const proc = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", "--no-first-run", "--hide-scrollbars", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", `--user-data-dir=${profil}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
    process.on("exit", () => proc.kill());
    const ws = await new Promise((ok, non) => { let t = ""; proc.stderr.on("data", d => { t += d; const m = t.match(/ws:\/\/\S+/); if (m) ok(m[0]); }); proc.on("exit", () => non(new Error("Chrome arrete : " + t.slice(0, 200)))); });
    const so = new WebSocket(ws); await new Promise(ok => so.addEventListener("open", ok));
    let id = 0; const att = new Map(), ecoute = new Set();
    so.addEventListener("message", m => { const d = JSON.parse(m.data); if (d.id) { const a = att.get(d.id); att.delete(d.id); d.error ? a[1](new Error(d.error.message)) : a[0](d.result); } else ecoute.forEach(f => f(d)); });
    const env = (method, params = {}, sessionId) => new Promise((ok, non) => { const n = ++id; att.set(n, [ok, non]); setTimeout(() => { if (att.delete(n)) non(new Error("Chrome ne repond pas : " + method)); }, +process.env.BANC_DELAI || 45000).unref(); so.send(JSON.stringify({ id: n, method, params, sessionId })); });
    return {
        async page(largeur = 1440, hauteur = 900, { mobile = largeur < 768, theme = "light", echelle = 1 } = {}) {
            const { browserContextId } = await env("Target.createBrowserContext");
            const { targetId } = await env("Target.createTarget", { url: "about:blank", browserContextId });
            const { sessionId } = await env("Target.attachToTarget", { targetId, flatten: true });
            const e = (m, p) => env(m, p, sessionId), erreurs = [];
            ecoute.add(d => {
                if (d.sessionId !== sessionId) return;
                if (d.method === "Runtime.exceptionThrown") erreurs.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text);
                if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") erreurs.push(d.params.args.map(a => a.value || a.description).join(" "));
                if (d.method === "Page.javascriptDialogOpening") e("Page.handleJavaScriptDialog", { accept: true });
            });
            await Promise.all([e("Runtime.enable"), e("Page.enable"), e("Emulation.setDeviceMetricsOverride", { width: largeur, height: hauteur, deviceScaleFactor: echelle, mobile }), e("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: theme }] })]);
            const p = {
                erreurs, envoyer: e, ecouter: f => ecoute.add(d => { if (d.sessionId === sessionId) f(d); }),
                aller: async u => { const fini = new Promise(ok => { const f = d => { if (d.sessionId === sessionId && d.method === "Page.loadEventFired") { ecoute.delete(f); ok(); } }; ecoute.add(f); }); await e("Page.navigate", { url: u }); await fini; },
                js: async x => { const r = await e("Runtime.evaluate", { expression: x, awaitPromise: true, returnByValue: true, userGesture: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; },
                attendre: async (x, ms = 20000) => { const fin = Date.now() + ms; while (Date.now() < fin) { if (await p.js(x)) return true; await new Promise(o => setTimeout(o, 60)); } throw new Error("attente depassee : " + x); },
                capture: async (clip) => await e("Page.bringToFront") && Buffer.from((await e("Page.captureScreenshot", { format: "png", captureBeyondViewport: !!clip, clip: clip && { scale: 1, ...clip } })).data, "base64"),
                entrer: async (url, mdp, theme) => {
                    await p.aller(url + "/admin.html");
                    await p.js(`${theme ? `localStorage.setItem("lsg_theme",${JSON.stringify(theme)});document.documentElement.dataset.theme=${JSON.stringify(theme)};` : ""}document.getElementById("loginUser").value="essai";document.getElementById("loginPass").value=${JSON.stringify(mdp)};doLogin()`);
                },
                fermer: () => env("Target.disposeBrowserContext", { browserContextId }),
            };
            return p;
        },
        async arreter() { const mort = new Promise(ok => proc.once("exit", ok)); await env("Browser.close").catch(() => { }); so.close(); await mort; try { rmSync(profil, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* profil temporaire */ } },
    };
}

if (process.argv[1] && path.basename(process.argv[1]) === "banc.mjs") {
    const b = await demarrer({ port: +process.argv[2] || 8791, imagesEnLigne: true });
    console.log(`${b.url}/admin.html   (mot de passe d'essai : variable BANC_MDP)`);
}
