// Parcours complet du tableau de bord : clique chaque bouton a la souris, d'abord « Annuler », puis « Confirmer »,
// et note appels, ecritures, messages et erreurs. Aucun reseau, aucun secret : faux GitHub du banc.
//   node parcours.mjs <page|-> <service|-> <resultat.json>
import path from "node:path";
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { demarrer, navigateur } from "./banc.mjs";

export const ONGLETS = ["overview", "articles", "blog", "gallery", "topics", "media", "health", "runs", "build", "backups", "generator", "guide"];
const pause = ms => new Promise(ok => setTimeout(ok, ms));

// Pose dans la page : journal des appels, des confirmations, des messages, des fenetres ouvertes et des changements.
const SONDE = `(() => {
    const j = window.__j = { req: [], dit: [], toasts: [], fen: [], mut: 0, enCours: 0, reponse: false };
    const f0 = window.fetch;
    window.fetch = async (u, o = {}) => { const e = { u: String(u), m: o.method || "GET", s: null }; j.req.push(e); j.enCours++; try { const r = await f0(u, o); e.s = r.status; return r; } catch (x) { e.s = "ERR " + x.message; throw x; } finally { j.enCours--; } };
    window.confirm = m => { j.dit.push(m); return j.reponse; };
    window.open = u => { j.fen.push(String(u)); return null; };
    const t0 = window.toast; window.toast = (m, t) => { j.toasts.push([t || "success", String(m)]); t0(m, t); };
    new MutationObserver(l => { j.mut += l.filter(m => !(m.target.closest && m.target.closest("#toast"))).length; }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
    const visible = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
    const cle = e => {
        let c = e.getAttribute("onclick") || "";
        if (!/^(triggerAction|ouvrir|document)/.test(c)) c = c.replace(/'(?:img\\d+|cover)'/g, m => m.startsWith("'img") ? "'imgN'" : m).replace(/\\('[^']*'/, "('…'").replace(/, ?\\d+\\)/g, ",N)");
        if (e.classList.contains("scan-header")) return e.closest("#galleryList") ? "carte d'article" : "";
        if (e.tagName === "A") return "lien|" + (e.classList.contains("btn") ? e.textContent.trim() : "titre");
        return e.tagName.toLowerCase() + "|" + c + "|" + (/^(TEXTAREA|INPUT|IMG|svg)$/.test(e.tagName) ? e.id || e.className.baseVal || e.className : (e.textContent.trim() || e.title).replace(/[0-9]+/g, "N").slice(0, 40));
    };
    const trouver = r => [...document.querySelectorAll(r)].flatMap(x => [...x.querySelectorAll("button,a[href],label.btn,textarea,input:not([type=file]),img[onclick],.scan-header,svg[tabindex]")]).filter(visible);
    window.__liste = r => [...new Set(trouver(r).map(cle).filter(Boolean))];
    window.__viser = (r, k) => {
        const e = trouver(r).find(x => cle(x) === k); if (!e) return null;
        e.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
        const b = e.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2, sous = document.elementFromPoint(x, y);
        return { x, y, l: Math.round(b.width), h: Math.round(b.height), couvert: !(sous && (e.contains(sous) || sous.contains(e))), inactif: !!e.disabled, href: e.href || null, texte: (e.textContent.trim() || e.title || e.id || "").slice(0, 60), fonction: ((e.getAttribute("onclick") || "").replace(/^event\\.\\w+\\(\\); ?/, "").match(/^(\\w+)\\(/) || [])[1] || null };
    };
    window.__modale = () => document.getElementById("deleteModal")?.classList.contains("show") ? "deleteModal" : document.getElementById("confirmModal")?.style.display === "flex" ? "confirmModal" : document.getElementById("lightboxModal")?.classList.contains("active") ? "lightboxModal" : "";
    window.__remettre = () => { Object.assign(j, { req: [], dit: [], toasts: [], fen: [], mut: 0 }); };
})()`;

export async function parcourir({ page = null, service, n, dire = () => { } }) {
    const b = await demarrer({ page, ...(service ? { service } : {}) });
    const p = await n.page(1440, 900);
    await p.envoyer("Emulation.setFocusEmulationEnabled", { enabled: true }); // sinon la souris attend une image par seconde
    const dossier = mkdtempSync(path.join(tmpdir(), "parcours-lsg-"));
    const txt = path.join(dossier, "mots.txt"), csv = path.join(dossier, "ventes.csv");
    writeFileSync(txt, "mot cle importe é – 1\nmot cle importe 2\n");
    writeFileSync(csv, 'Date,Buyer,Product Name,Price,Earnings\n12/01/2026,"Doe, J","Mazes, Vol. 1",$3.00,$2.40\n12/02/2026,X,Mazes 2,$3.00,$2.60\n');
    await p.envoyer("Network.enable"); await p.envoyer("Network.setBlockedURLs", { urls: ["*raw.githubusercontent.com*", "*littlesmartgenius.com*"] });
    await p.envoyer("DOM.enable"); await p.envoyer("Page.setInterceptFileChooserDialog", { enabled: true });
    let fichierDemande = 0;
    p.ecouter(d => { if (d.method === "Page.fileChooserOpened") { fichierDemande++; p.js("document.querySelector('.panel.active input[type=file]').accept").then(a => p.envoyer("DOM.setFileInputFiles", { files: [/csv/.test(a) ? csv : txt], backendNodeId: d.params.backendNodeId })); } });

    await p.entrer(b.url, b.etat.motDePasse);
    await p.attendre('document.getElementById("app").style.display==="block"');
    await p.attendre('!["—","..."].includes(document.getElementById("s-health").textContent)', 60000).catch(() => { });
    await p.js(SONDE);

    const calme = async (max = 120000) => { // plus d'appel en cours, plus de changement pendant 300 ms
        const fin = Date.now() + max; let avant = -1, stable = 0;
        while (Date.now() < fin) {
            const [e, m, s] = await p.js('[__j.enCours, __j.mut + __j.req.length + __j.toasts.length, !!document.querySelector(".panel.active .spinner")]');
            stable = e === 0 && m === avant && !s ? stable + 1 : 0; avant = m;
            if (stable >= 3) return true;
            await pause(100);
        }
        return false;
    };
    const souris = async (x, y) => { for (const type of ["mouseMoved", "mousePressed", "mouseReleased"]) await p.envoyer("Input.dispatchMouseEvent", { type, x, y, button: type === "mouseMoved" ? "none" : "left", clickCount: type === "mouseMoved" ? 0 : 1 }); };
    const repos = async () => { await p.envoyer("Input.dispatchMouseEvent", { type: "mouseMoved", x: 1, y: 1 }); await pause(80); };
    const cliquer = async s => { const c = await p.js(`(()=>{const e=document.querySelector(${JSON.stringify(s)});const b=e.getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()`); await souris(...c); };
    const ouvrir = async t => {
        await p.js(`(()=>{document.getElementById("deleteModal")?.classList.remove("show");const c=document.getElementById("confirmModal");if(c)c.style.display="none";document.getElementById("lightboxModal")?.classList.remove("active")})()`);
        if (!await p.js(`document.getElementById("panel-${t}").classList.contains("active")`)) await p.js(`document.querySelector('[data-tab=${t}]').click()`);
        await calme();
        if (t === "gallery") { // ouvre un article qui a une couverture et au moins deux images
            await p.js(`(()=>{const c=[...document.querySelectorAll("#galleryList .scan-card")].find(x=>{const s=x.querySelector("h4").textContent;return +x.querySelector(".badge").textContent.match(/\\d+/)[0]>=4&&!/badge-error/.test(x.querySelector(".scan-header").innerHTML)});if(c&&!c.querySelector(".gallery-detail.show"))c.querySelector(".scan-header").click()})()`);
            await calme();
        }
    };
    const releve = async () => {
        const j = await p.js('({req:__j.req,dit:__j.dit,toasts:__j.toasts,fen:__j.fen,mut:__j.mut,modale:__modale(),onglet:document.querySelector(".panel.active").id.slice(6)})');
        return {
            appels: j.req.map(r => `${r.m} ${decodeURIComponent(r.u).replace(/^http:\/\/localhost:\d+/, "").replace(/\?t=.*$/, "").slice(0, 150)} -> ${r.s}`),
            refus: j.req.filter(r => !(r.s >= 200 && r.s < 400) && !/raw\.githubusercontent/.test(r.u) && !(r.s === 404 && /\/contents\/images\//.test(r.u))).map(r => `${r.u.replace(/^.*\?/, "").slice(0, 90)} -> ${r.s}`),
            ecritures: b.etat.journal.ecritures.map(e => `${e.methode} ${e.chemin}${e.corps?.inputs ? " " + JSON.stringify(e.corps.inputs) : ""}`),
            confirmations: j.dit, messages: j.toasts, fenetres: j.fen, changements: j.mut, modale: j.modale, onglet: j.onglet, erreurs: p.erreurs.splice(0), fichierDemande,
        };
    };
    const remettre = async rep => { b.etat.journal.ecritures.length = 0; p.erreurs.length = 0; fichierDemande = 0; await p.js(`__remettre();__j.reponse=${rep}`); };

    const resultats = [];
    const agir = async (onglet, racine, cle) => {
        const un = async rep => {
            await ouvrir(onglet);
            if (/bulkFixSeo/.test(cle)) await p.js("globalSeoList=globalSeoList.filter(a=>a.seo&&a.seo.issues.length).slice(0,3)"); // trois articles suffisent
            await repos(); // une infobulle encore ouverte deplace les boutons
            let v = await p.js(`__viser(${JSON.stringify(racine)},${JSON.stringify(cle)})`);
            if (!v) return null;
            await remettre(rep);
            v.fonctionAbsente = v.fonction ? await p.js(`typeof ${v.fonction}!=="function"`) : false;
            await p.envoyer("Input.dispatchMouseEvent", { type: "mouseMoved", x: v.x, y: v.y });
            const w = await p.js(`__viser(${JSON.stringify(racine)},${JSON.stringify(cle)})`);
            v = { ...v, x: w.x, y: w.y, couvert: w.couvert, bouge: Math.round(Math.hypot(w.x - v.x, w.y - v.y)) };
            await souris(v.x, v.y);
            const c1 = await calme(); const m = await p.js("__modale()");
            if (m === "confirmModal") { await cliquer(rep ? "#confirmBtnOk" : "#confirmBtnCancel"); await calme(); }
            if (m === "deleteModal") { await cliquer(rep ? "#confirmDeleteBtn" : "#deleteModal .btn:not(.btn-red)"); await calme(); }
            const r = { ...v, ...await releve(), modaleVue: m, termine: c1 };
            if (/regenerateImage/.test(cle) && rep) { await pause(3300); await calme(); } // la page relit la galerie 3 s apres
            return r;
        };
        const premier = await un(false);
        if (!premier) { resultats.push({ onglet, cle, introuvable: true }); return; }
        if (premier.href && !premier.fonction) { resultats.push({ onglet, cle, ...premier, aPart: true }); return; }
        const demande = premier.confirmations.length > 0 || ["confirmModal", "deleteModal"].includes(premier.modaleVue);
        const r = demande ? await un(true) : premier;
        const effet = r.appels.length || r.messages.length || r.confirmations.length || r.fenetres.length || r.changements || r.modale || r.fichierDemande || r.onglet !== onglet;
        resultats.push({ onglet, cle, ...r, demande, ecrituresApresAnnuler: demande ? premier.ecritures : [], mort: !effet });
        dire(`${onglet} · ${r.texte || cle}`);
    };

    for (const t of ONGLETS) {
        await ouvrir(t);
        const racine = `#panel-${t}`, faits = new Set();
        for (let tour = 0; tour < 4; tour++) { // recommence tant qu'un clic fait apparaitre de nouveaux boutons
            await ouvrir(t);
            const l = (await p.js(`__liste("${racine}")`)).filter(k => !faits.has(k));
            if (!l.length) break;
            for (const k of l) {
                faits.add(k);
                const v = await p.js(`__viser("${racine}",${JSON.stringify(k)})`);
                if (v && (v.href && !v.fonction || /^(textarea|input|svg)\|/.test(k))) { resultats.push({ onglet: t, cle: k, ...v, aPart: true }); continue; } // champs et liens : essayes a part
                await agir(t, racine, k);
            }
        }
    }
    for (const k of (await p.js('__liste("#app")')).filter(k => /toggleTheme|refreshAll/.test(k))) await agir("overview", "#app", k);

    // ── Essais qui demandent plus d'un clic ─────────────────
    const plus = {}, essai = async (nom, f) => { try { plus[nom] = await f(); } catch (e) { plus[nom] = "ECHEC " + e.message.slice(0, 200); } };
    await essai("motsClesTexteIntact", async () => {
        await ouvrir("topics"); await p.js("loadKeywordsEditor()"); await calme(); await remettre(true);
        const t = await p.js(`(()=>{const t=document.getElementById("kwTextarea");t.value+="\\nété – l'école “100 %” 😀";t.dispatchEvent(new Event("input"));return t.value})()`);
        await p.js("saveKeywords()"); await calme();
        const e = b.etat.journal.ecritures.find(x => /keywords\.txt$/.test(x.chemin)); if (!e) return "aucune ecriture";
        return Buffer.from(e.corps.content, "base64").toString("utf8") === t ? "ok" : "TEXTE ABIME";
    });
    await essai("visionneuse", async () => {
        await ouvrir("gallery"); await remettre(true);
        await p.js('document.querySelector(".gallery-detail.show .gallery-img").click()');
        const titre = () => p.js('document.getElementById("lightboxTitle").textContent'), touche = async k => { for (const type of ["keyDown", "keyUp"]) await p.envoyer("Input.dispatchKeyEvent", { type, key: k, code: k }); await pause(60); };
        const a = await titre(); await touche("ArrowRight"); const c = await titre(); await touche("ArrowLeft"); const d = await titre(); await touche("Escape");
        return a === d && a !== c && await p.js("__modale()") === "" ? "ok" : JSON.stringify([a, c, d, await p.js("__modale()")]);
    });
    await essai("courbeAuClavier", async () => {
        await ouvrir("overview"); if (!await p.js('!!document.querySelector("#trace svg")')) return "pas de courbe (service v1)";
        await p.js('document.querySelector("#trace svg").focus()'); const lire = () => p.js('document.querySelector("#trace .bulle").textContent'), a = await lire();
        for (const type of ["keyDown", "keyUp"]) await p.envoyer("Input.dispatchKeyEvent", { type, key: "ArrowLeft", code: "ArrowLeft" });
        const c = await lire(); return a && c && a !== c ? "ok" : JSON.stringify([a, c]);
    });
    await essai("liensArticles", async () => {
        await ouvrir("articles");
        const l = await p.js('[...document.querySelectorAll("#articlesTbody a[href]")].map(a=>new URL(a.href).pathname)');
        const s = new Set((await import("./faux_github.mjs")).lireArbre().map(x => "/" + x.path)); const m = l.filter(x => !s.has(decodeURIComponent(x)));
        return m.length ? `${m.length} liens morts sur ${l.length} : ${m.slice(0, 3)}` : l.length ? `ok (${l.length})` : "aucun lien";
    });
    await essai("sortir", async () => {
        await p.js('document.querySelector("[onclick=\\"logout()\\"]").click()').catch(() => { }); await pause(1200);
        return await p.js('!localStorage.getItem("lsg_token")&&getComputedStyle(document.getElementById("app")).display==="none"') ? "ok" : "reste connecte";
    });
    await essai("pauseApres3Refus", async () => {
        for (let i = 0; i < 3; i++) { await p.entrer(b.url, "faux"); await pause(500); }
        return await p.js('document.getElementById("loginBtn").disabled&&document.getElementById("lockoutMsg").classList.contains("show")') ? "ok" : "pas de pause";
    });
    await p.fermer(); b.arreter(); rmSync(dossier, { recursive: true, force: true });
    return { resultats, plus };
}

if (process.argv[1] && path.basename(process.argv[1]) === "parcours.mjs") {
    const ou = x => x && x !== "-" ? x : undefined, n = await navigateur(), t0 = Date.now();
    try {
        const r = await parcourir({ page: ou(process.argv[2]), service: ou(process.argv[3]), n, dire: t => console.log(t) });
        writeFileSync(process.argv[4], JSON.stringify(r, null, 1));
        console.log(`${r.resultats.length} commandes, ${Math.round((Date.now() - t0) / 1000)} s`);
    } finally { await n.arreter(); }
}
