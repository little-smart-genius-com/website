// Faux GitHub + faux Google Analytics pour essayer workers/admin-api/index.js sans reseau ni secret.
// Les fichiers viennent du depot local ; les limites documentees de GitHub et de Cloudflare sont imitees.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { webcrypto } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const RACINE = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const LIMITE_DOSSIER = 1000;        // API contents : 1 000 entrees au plus par dossier
const LIMITE_CONTENU = 1024 * 1024; // API contents : pas de contenu au-dela de 1 Mo

let arbre = null;
export function lireArbre() {
    if (arbre) return arbre;
    const brut = execFileSync("git", ["ls-tree", "-r", "-t", "-z", "HEAD"], { cwd: RACINE, maxBuffer: 1 << 28 }).toString("utf8");
    arbre = brut.split("\0").filter(Boolean).map(l => {
        const [tete, p] = l.split("\t");
        const [, type, sha] = tete.split(" ");
        return { path: p, type, sha };
    });
    return arbre;
}

export function lireFichier(p) {
    const abs = path.join(RACINE, p);
    if (!abs.startsWith(RACINE) || !existsSync(abs)) return null;
    const buf = readFileSync(abs);
    return /\.(json|js|html|xml|txt|csv|css)$/.test(p) ? Buffer.from(buf.toString("utf8").replace(/\r\n/g, "\n")) : buf;
}

const rep = (o, status = 200) => new Response(status === 204 ? null : JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });

const ACTIONS_WORKFLOW = () => {
    const y = lireFichier(".github/workflows/autoblog.yml").toString();
    const bloc = y.slice(y.indexOf("options:"), y.indexOf("slug:"));
    return [...bloc.matchAll(/^\s+- ([a-z-]+)$/gm)].map(m => m[1]);
};

const jours = n => new Date(Date.now() - n * 864e5).toISOString();
const RUNS = [
    ["Deploy to GitHub Pages", "push", "in_progress", null, 0.01], ["IndexNow Auto Submit", "schedule", "completed", "success", 0.3],
    ["Scan TPT Store", "schedule", "completed", "success", 0.6], ["Daily Auto-Blog V6", "workflow_dispatch", "completed", "failure", 1.4],
    ["IndexNow Auto Submit", "schedule", "completed", "success", 1.3], ["Scan TPT Store", "schedule", "completed", "success", 2.6],
    ["Deploy to GitHub Pages", "push", "completed", "success", 2.7],
].map(([name, event, status, conclusion, j], i) => ({ id: 900 - i, run_number: 400 - i, name, display_title: name, event, status, conclusion, created_at: jours(j), updated_at: jours(j), html_url: "https://github.com/little-smart-genius-com/website/actions" }));
const RELEASES = [{ id: 1, tag_name: "snapshot-avant-l-ete", name: "📸 avant-l'été", created_at: jours(30), body: JSON.stringify({ commit: "c84b4baa", articles: 840, images: 3360 }), zipball_url: "https://api.github.com/repos/x/y/zipball/z" }];

function ga(corps) {
    const v = (...a) => a.map(value => ({ value: String(value) }));
    const d = (corps.dimensions || []).map(x => x.name).join();
    if (d === "dateRange") return { rows: [["day", 41, 96, 70], ["week", 312, 731, 82], ["month", 1284, 2910, 88]].map(r => ({ dimensionValues: v(r[0]), metricValues: v(...r.slice(1)) })) };
    if (d === "date") return { rows: Array.from({ length: 30 }, (_, i) => ({ dimensionValues: v(jours(29 - i).slice(0, 10).replace(/-/g, "")), metricValues: v(Math.round(34 + 11 * Math.sin(i / 2.2) + i * .6), Math.round(80 + 24 * Math.sin(i / 2.2) + i)) })) };
    if (d === "pagePath") return { rows: [["/freebies.html", 212, 388], ["/", 190, 301], ["/products.html", 101, 177]].map(r => ({ dimensionValues: v(r[0]), metricValues: v(r[1], r[2]) })) };
    if (d === "eventName" || d === "linkUrl") return { rows: [["https://www.teacherspayteachers.com/store/little-smart-genius", 64]].map(r => ({ dimensionValues: v(r[0]), metricValues: v(r[1]) })) };
    if (d === "country") return { rows: [["United States", 702, 1650], ["France", 121, 260], ["Canada", 96, 201], ["United Kingdom", 74, 150], ["Australia", 41, 80]].map(r => ({ dimensionValues: v(r[0]), metricValues: v(r[1], r[2]) })) };
    if (d === "city,country") return { rows: [["Ashburn", "United States", 60, 90], ["Paris", "France", 44, 88], ["Toronto", "Canada", 30, 61]].map(r => ({ dimensionValues: v(r[0], r[1]), metricValues: v(r[2], r[3]) })) };
    if (d === "country,city") return { rows: [["United States", "Austin", 2], ["France", "Lyon", 1]].map(r => ({ dimensionValues: v(r[0], r[1]), metricValues: v(r[2]) })) };
    return { rows: [{ metricValues: v(3) }] };
}

/** Remplace fetch pour une requete au service. journal.ecritures recoit toutes les ecritures. */
export function fauxFetch({ sousRequetes = 50, journal = { ecritures: [], appels: [] }, panne = null } = {}) {
    let n = 0;
    return async (url, opts = {}) => {
        if (++n > sousRequetes) throw new Error("Too many subrequests.");
        url = String(url);
        journal.appels.push(url);
        if (panne && panne(url)) return rep({ message: "panne simulee" }, 502);
        if (url.startsWith("https://oauth2.googleapis.com/")) return rep({ access_token: "faux-jeton" });
        if (url.startsWith("https://analyticsdata.googleapis.com/")) return rep(ga(JSON.parse(opts.body)));
        const u = new URL(url);
        if (u.hostname === "hook.essai.test") { journal.ecritures.push({ methode: "POST", chemin: "make", corps: JSON.parse(opts.body) }); return rep({}, 200); }
        if (u.hostname !== "api.github.com") return rep({ message: "hors banc : " + u.hostname }, 599);
        const p = decodeURIComponent(u.pathname).replace(/^\/repos\/[^/]+\/[^/]+\//, "");
        const methode = opts.method || "GET";
        if (methode !== "GET") {
            const corps = opts.body ? JSON.parse(opts.body) : {};
            journal.ecritures.push({ methode, chemin: p, corps });
            if (/dispatches$/.test(p) && p.includes("autoblog.yml") && !ACTIONS_WORKFLOW().includes(corps.inputs?.action)) return rep({ message: `Provided value '${corps.inputs?.action}' for input 'action' not in the list of allowed values` }, 422);
            if (p.startsWith("contents/")) { // GitHub exige l'empreinte du fichier remplace ou supprime
                const n = lireArbre().find(x => x.path === p.slice(9));
                if (n && !corps.sha) return rep({ message: `"sha" wasn't supplied.` }, 422);
                if (n && corps.sha !== n.sha) return rep({ message: `${p} does not match ${corps.sha}` }, 409);
            }
            return /dispatches$/.test(p) || methode === "DELETE" && !p.startsWith("contents") ? rep(null, 204) : rep({ content: {}, object: { sha: "f".repeat(40) } }, 200);
        }
        let m;
        if ((m = p.match(/^contents\/?(.*)$/))) {
            const chemin = m[1].replace(/\/$/, "");
            const t = lireArbre();
            const noeud = t.find(x => x.path === chemin);
            if (chemin && !noeud) return rep({ message: "Not Found" }, 404);
            if (!chemin || noeud.type === "tree") {
                const pre = chemin ? chemin + "/" : "";
                return rep(t.filter(x => x.path.startsWith(pre) && x.path !== chemin && !x.path.slice(pre.length).includes("/")).slice(0, LIMITE_DOSSIER)
                    .map(x => ({ name: x.path.slice(pre.length), path: x.path, sha: x.sha, type: x.type === "tree" ? "dir" : "file" })));
            }
            const buf = lireFichier(chemin);
            if (!buf && chemin.startsWith("images/") && !/raw/.test(opts.headers?.Accept || "")) return rep({ name: path.basename(chemin), sha: noeud.sha, size: 1, content: "", encoding: "none" });
            if (!buf) return rep({ message: "hors copie locale" }, 404);
            if (/raw/.test(opts.headers?.Accept || "")) return new Response(buf);
            const gros = buf.length > LIMITE_CONTENU;
            return rep({ name: path.basename(chemin), sha: noeud.sha, size: buf.length, content: gros ? "" : buf.toString("base64"), encoding: gros ? "none" : "base64" });
        }
        if ((m = p.match(/^git\/trees\/[^:]+(?::(.*))?$/))) {
            const pre = m[1] ? m[1].replace(/\/$/, "") + "/" : "";
            const rec = u.searchParams.has("recursive");
            const tree = lireArbre().filter(x => x.path.startsWith(pre) && (rec || !x.path.slice(pre.length).includes("/"))).map(x => ({ path: x.path.slice(pre.length), type: x.type, sha: x.sha }));
            return tree.length ? rep({ sha: "arbre", tree, truncated: false }) : rep({ message: "Not Found" }, 404);
        }
        if (p.startsWith("actions/runs")) return rep({ workflow_runs: RUNS });
        if (p === "releases") return rep(RELEASES);
        if (p.startsWith("releases/tags/")) { const r = RELEASES.find(x => x.tag_name === p.slice(14)); return r ? rep(r) : rep({ message: "Not Found" }, 404); }
        if (p.startsWith("git/ref/")) return rep({ object: { sha: "a".repeat(40) } });
        return rep({ message: "Not Found" }, 404);
    };
}

let cle = null;
/** Environnement du service, avec un mot de passe et une cle tires au hasard a chaque essai. */
export async function fauxEnv(motDePasse) {
    if (!cle) {
        const paire = await webcrypto.subtle.generateKey({ name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
        cle = Buffer.from(await webcrypto.subtle.exportKey("pkcs8", paire.privateKey)).toString("base64");
    }
    return { ADMIN_PASSWORD: motDePasse, MAKECOM_WEBHOOK_URL: "https://hook.essai.test/make", SITE_URL: "https://littlesmartgenius.com", GA_PROPERTY_ID: "1", GA_CLIENT_EMAIL: "essai@exemple.test", GA_PRIVATE_KEY: cle };
}
