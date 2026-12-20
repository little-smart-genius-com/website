/* Little Smart Genius : donnees du tableau de bord (admin.html).
 * Lit directement les fichiers publics du site et du depot, pour ne pas dependre des limites du service
 * admin-api (API contents de GitHub : 1 000 fichiers par dossier ; Cloudflare : sous-requetes par appel).
 * Aucun mot de passe ni jeton ici. */
(function (racine) {
    "use strict";
    const DEPOT = "little-smart-genius-com/website";
    const CFG = {
        site: "https://littlesmartgenius.com",
        api: "https://api.github.com/repos/" + DEPOT,
        raw: "https://raw.githubusercontent.com/" + DEPOT + "/main/",
        local: "/",            // articles.json, sitemap.xml et articles/ sont servis par le site lui-meme
        validite: 10 * 60e3,   // GitHub sans jeton : 60 appels par heure et par adresse
    };
    const CLE = "lsg_index_v1";
    const provisoire = s => /placehold\.co/i.test(s || "");

    async function lire(url, genre) {
        const r = await fetch(url, { cache: "no-cache" });
        if (!r.ok) {
            if (r.status === 403 || r.status === 429) throw new Error("GitHub limite les lectures (60 par heure). Réessayez plus tard.");
            throw new Error(`Lecture impossible : ${url.split("?")[0].split("/").pop()} (HTTP ${r.status})`);
        }
        return genre === "texte" ? r.text() : r.json();
    }

    // ── Liste des fichiers du depot ─────────────────────────
    function construireIndex(arbre) {
        const ix = { t: Date.now(), articles: [], images: [], instagram: [], archives: [], blog: 0 };
        for (const n of arbre) {
            if (n.type !== "blob") continue;
            const p = n.path;
            if (p.startsWith("images/")) ix.images.push(p.slice(7));
            else if (p.startsWith("articles/") && p.endsWith(".html")) ix.articles.push(p.slice(9, -5));
            else if (p.startsWith("instagram/") && /\.(jpe?g|png|webp)$/i.test(p)) ix.instagram.push(p.slice(10));
            else if (p.startsWith("data/archive_posts/") && p.endsWith(".json")) ix.archives.push(p.slice(19, -5).replace(/-\d{9,}$/, ""));
            else if (/^posts\/.+\.json$/.test(p)) ix.archives.push(p.slice(6, -5).replace(/-\d{9,}$/, ""));
            else if (/^blog\/.+\.html$/.test(p)) ix.blog++;
        }
        return ix;
    }
    // Empreinte d'un fichier du depot (demandee par GitHub pour le remplacer) ; null s'il n'existe pas.
    async function empreinte(chemin) {
        const r = await fetch(`${CFG.api}/contents/${chemin.split("/").map(encodeURIComponent).join("/")}?ref=main`, { cache: "no-store" });
        if (r.status === 404) return null;
        if (!r.ok) throw new Error(`Image actuelle illisible sur GitHub (HTTP ${r.status}). Réessayez plus tard.`);
        return (await r.json()).sha;
    }
    let memoire = null;
    async function index(forcer) {
        if (!forcer) {
            if (!memoire) { try { memoire = JSON.parse(sessionStorage.getItem(CLE)); } catch { memoire = null; } }
            if (memoire && Date.now() - memoire.t < CFG.validite) return memoire;
        }
        const d = await lire(CFG.api + "/git/trees/main?recursive=1");
        if (!d.tree || d.truncated) throw new Error("Liste des fichiers GitHub incomplète.");
        memoire = construireIndex(d.tree);
        try { sessionStorage.setItem(CLE, JSON.stringify(memoire)); } catch { /* stockage plein : la memoire suffit */ }
        return memoire;
    }

    // ── Articles et etat des fichiers ───────────────────────
    function enrichir(liste, ix) {
        const parSlug = new Map();
        liste.forEach(a => { if (a.slug) parSlug.set(a.slug, a); });
        const html = new Set(ix.articles), archives = new Set(ix.archives), images = new Set(ix.images);
        const ig = new Set(ix.instagram.map(n => n.replace(/-ig-\d+\.\w+$/, "")));
        const corps = new Map();
        for (const n of ix.images) {
            const m = n.includes("/") ? null : n.match(/^(.+)-img(\d+)(?:-(\d+))?\.\w+$/);
            if (!m) continue;
            const cle = m[1] + "|" + (m[3] || "");
            if (!corps.has(cle)) corps.set(cle, []);
            corps.get(cle).push(n);
        }
        return Array.from(parSlug.values()).map(a => {
            const couv = (a.image || "").replace(/^\/?images\//, "");
            const enAttente = provisoire(a.image);
            const couvPresente = !enAttente && images.has(couv);
            const m = couv.match(/^(.+)-cover(?:-(\d+))?\.\w+$/);
            const base = m ? m[1] : a.slug, ts = m && m[2] ? m[2] : "";
            const contenu = (corps.get(base + "|" + ts) || []).slice().sort((x, y) => +x.match(/-img(\d+)/)[1] - +y.match(/-img(\d+)/)[1]);
            const hasHtml = html.has(a.slug), hasOg = images.has(`og/${a.slug}.jpg`);
            return {
                ...a, hasHtml, hasOg, hasPost: archives.has(a.slug), hasInstagram: ig.has(a.slug),
                coverPending: enAttente, coverFiles: couvPresente ? [couv] : [], coverCount: couvPresente ? 1 : 0,
                contentImgFiles: contenu, contentImgCount: contenu.length,
                health: !hasHtml || !couvPresente ? "error" : !hasOg ? "warning" : "ok",
                viewUrl: `${CFG.site}/articles/${a.slug}.html`,
            };
        });
    }
    async function articles(forcer) {
        const [ix, d] = await Promise.all([index(forcer), lire(CFG.local + "articles.json")]);
        const l = enrichir(d.articles || [], ix);
        return { articles: l, total: l.length, index: ix };
    }

    // Score : part des articles en regle (une erreur compte 1, un avertissement 0,25, une info 0).
    function verifier(l, ix, sitemap) {
        const issues = [], dettes = new Map();
        const noter = (slug, type, cat, msg) => {
            issues.push({ type, cat, msg, slug });
            const poids = type === "error" ? 1 : type === "warning" ? .25 : 0;
            dettes.set(slug, Math.min(1, (dettes.get(slug) || 0) + poids));
        };
        const connus = new Set(l.map(a => a.slug));
        for (const a of l) {
            if (!a.hasHtml) noter(a.slug, "error", "build", `Dans l'index mais sans page : ${a.slug}`);
            if (a.coverPending) noter(a.slug, "error", "image", `Couverture provisoire à remplacer : ${a.slug}`);
            else if (!a.coverCount) noter(a.slug, "error", "image", `Couverture introuvable : ${a.slug}`);
            else if (!a.hasOg) noter(a.slug, "warning", "partage", `Image de partage absente : ${a.slug}`);
            if (!a.hasPost) noter(a.slug, "warning", "source", `Source JSON absente : ${a.slug}`);
            if (sitemap && !sitemap.includes(`/articles/${a.slug}.html`)) noter(a.slug, "info", "sitemap", `Hors du plan du site (article regroupé vers un autre) : ${a.slug}`);
            if (!a.hasInstagram) noter(a.slug, "info", "instagram", `Pas d'image Instagram : ${a.slug}`);
        }
        ix.articles.forEach(s => { if (!connus.has(s)) noter(s, "warning", "index", `Page absente de articles.json : ${s}`); });
        const rang = { error: 0, warning: 1, info: 2 };
        issues.sort((x, y) => rang[x.type] - rang[y.type]);
        const total = new Set([...connus, ...ix.articles]).size || 1;
        const dette = [...dettes.values()].reduce((s, x) => s + x, 0);
        const aTraiter = issues.filter(i => i.type !== "info").length;
        return { score: Math.round(100 * (1 - dette / total)), issues, issueCount: aTraiter, ...compter(ix) };
    }
    function compter(ix) {
        return {
            totalArticles: ix.articles.length, totalPosts: ix.archives.length, totalImages: ix.images.length,
            totalInstagram: ix.instagram.length, totalThumbs: ix.images.filter(n => n.startsWith("thumbs/") || n.includes("-thumb.")).length,
        };
    }
    async function sante(forcer) {
        const [a, sm] = await Promise.all([articles(forcer), lire(CFG.local + "sitemap.xml", "texte").catch(() => "")]);
        return { ...verifier(a.articles, a.index, sm), articles: a.articles };
    }

    // ── Analyse SEO d'une page ──────────────────────────────
    const texteAttr = s => s.replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#0?39;|&#x27;/g, "'").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
    function analyser(slug, html, images) {
        const balise = re => { const m = html.match(re); return m ? texteAttr(m[2] !== undefined ? m[2] : m[1]) : null; };
        const meta = (attr, nom) => balise(new RegExp(`<meta\\s+${attr}=["']${nom}["']\\s+content=(["'])([\\s\\S]*?)\\1`, "i"));
        const titre = balise(/<title>([^<]*)<\/title>/i), desc = meta("name", "description");
        const og = ["title", "description", "image"].map(n => meta("property", "og:" + n));
        const canonique = /<link\s+rel=["']canonical["']/i.test(html);
        const h1 = (html.match(/<h1[\s>]/gi) || []).length, h2 = (html.match(/<h2[\s>]/gi) || []).length;
        const details = [...html.matchAll(/<img[^>]+?src=["']([^"']+)["']/gi)].map(m => {
            const src = m[1];
            if (src.startsWith("data:")) return { src: "data:", filename: "image intégrée", exists: true, external: false };
            const u = new URL(src, CFG.site + "/articles/x.html"), interne = u.origin === CFG.site;
            const chemin = decodeURIComponent(u.pathname);
            return {
                src: src.slice(0, 120), filename: provisoire(src) ? "image provisoire (placehold.co)" : chemin.split("/").pop(), external: !interne,
                exists: provisoire(src) ? false : !interne || !images || !chemin.startsWith("/images/") || images.has(chemin.slice(8)),
            };
        });
        const sansAlt = (html.match(/<img(?![^>]*\balt=)[^>]*>/gi) || []).length;
        const mots = html.replace(/<script[\s\S]*?<\/script>/gi, "").replace(/<style[\s\S]*?<\/style>/gi, "").replace(/<[^>]*>/g, " ").split(/\s+/).filter(w => w.length > 1).length;
        let score = 100; const issues = [];
        const pb = (cout, msg) => { score -= cout; issues.push(msg); };
        if (!titre) pb(15, "Pas de titre de page"); else if (titre.length < 30) pb(5, `Titre trop court (${titre.length} signes)`); else if (titre.length > 65) pb(5, `Titre trop long (${titre.length} signes)`);
        if (!desc) pb(15, "Pas de description"); else if (desc.length < 110) pb(5, `Description trop courte (${desc.length} signes)`); else if (desc.length > 165) pb(5, `Description trop longue (${desc.length} signes)`);
        if (!h1) pb(15, "Pas de H1"); else if (h1 > 1) pb(5, `${h1} H1 (un seul recommandé)`);
        if (!h2) pb(5, "Pas de H2");
        ["og:title", "og:description", "og:image"].forEach((n, i) => { if (!og[i]) pb(3, "Pas de " + n); });
        if (!canonique) pb(3, "Pas d'adresse canonique");
        if (!details.length) pb(10, "Aucune image");
        if (sansAlt) pb(Math.min(10, sansAlt * 2), `${sansAlt} images sans texte alternatif`);
        if (mots < 500) pb(mots < 300 ? 15 : 10, `Contenu court (${mots} mots)`);
        const manquantes = details.filter(i => !i.exists);
        if (manquantes.length) pb(Math.min(40, manquantes.length * 5), `${manquantes.length} images manquantes ou provisoires`);
        const liens = [...html.matchAll(/<a[^>]+href=["']([^"'#][^"']*)["']/gi)].map(m => m[1]).filter(h => !/^(https?:|mailto:|javascript:|tel:)/i.test(h) || h.startsWith(CFG.site));
        return {
            slug, viewUrl: `${CFG.site}/articles/${slug}.html`,
            images: { total: details.length, missing: manquantes, missingCount: manquantes.length, details },
            seo: { score: Math.max(0, score), title: titre, titleLength: (titre || "").length, metaDescription: desc, metaDescLength: (desc || "").length, h1Count: h1, h2Count: h2, hasOgTags: og.every(Boolean), hasCanonical: canonique, imgCount: details.length, altMissing: sansAlt, wordCount: mots, issues },
            links: { internal: liens.length, details: liens.slice(0, 20) },
        };
    }
    async function analyse(slugs, avancer) {
        const ix = await index(), images = new Set(ix.images);
        const liste = slugs || ix.articles, res = new Array(liste.length);
        let suivant = 0, faits = 0;
        await Promise.all(Array.from({ length: 8 }, async () => {
            while (suivant < liste.length) {
                const i = suivant++, s = liste[i];
                try { res[i] = analyser(s, await lire(`${CFG.local}articles/${encodeURIComponent(s)}.html`, "texte"), images); }
                catch (e) { res[i] = { slug: s, error: e.message }; }
                faits++; if (avancer) avancer(faits, liste.length);
            }
        }));
        const ok = res.filter(r => !r.error);
        return {
            articles: res, scanned: res.length, totalAvailable: liste.length,
            avgSeoScore: ok.length ? Math.round(ok.reduce((s, r) => s + r.seo.score, 0) / ok.length) : 0,
            totalMissingImages: ok.reduce((s, r) => s + r.images.missingCount, 0),
            articlesWithNoImages: ok.filter(r => !r.images.total).length,
        };
    }

    // ── Sujets ──────────────────────────────────────────────
    async function sujets() {
        const [used, kw, prod, grat] = await Promise.all([
            lire(CFG.raw + "data/used_topics.json"), lire(CFG.raw + "data/keywords.txt", "texte"),
            lire(CFG.local + "products_tpt.js", "texte"), lire(CFG.local + "download_links.js", "texte"),
        ]);
        const allKeywords = kw.split("\n").map(l => l.trim()).filter(l => l && !l.startsWith("#"));
        const deja = new Set(used.keyword || []), restants = allKeywords.filter(k => !deja.has(k));
        const m = prod.match(/window\.tptProducts\s*=\s*(\[[\s\S]+?\]);/);
        const produits = m ? JSON.parse(m[1]) : [];
        const gratuits = [...grat.matchAll(/"([^"]+)"\s*:\s*\{/g)].map(x => x[1]);
        return {
            used: { keyword: used.keyword || [], product: used.product || [], freebie: used.freebie || [] },
            remaining: { keyword: restants, keywordCount: restants.length }, allKeywords, keywordsRaw: kw,
            allProducts: produits.map(p => p[0]), allFreebies: gratuits, produits,
        };
    }

    const API = { CFG, index, empreinte, construireIndex, articles, enrichir, sante, verifier, compter, analyser, analyse, sujets, provisoire };
    racine.LSGData = API;
    if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
