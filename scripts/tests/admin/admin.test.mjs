// node --test scripts/tests/admin/admin.test.mjs   (Chrome installe ; ni reseau ni secret)
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
import { RACINE, lireFichier } from "./faux_github.mjs";
import { demarrer, navigateur, chromePresent } from "./banc.mjs";

const LSG = createRequire(import.meta.url)(path.join(RACINE, "admin-data.js"));
const page = readFileSync(path.join(RACINE, "admin.html"), "utf8");
const workflow = lireFichier(".github/workflows/autoblog.yml").toString();

test("analyse SEO : apostrophe dans la description, image provisoire, image absente", () => {
    const h = `<title>Math Puzzles that Kids Love to Solve | LSG</title><meta name="description" content="Boost kids' focus with ${"x".repeat(110)}"><h1>A</h1><h2>B</h2><img src="https://placehold.co/1" alt=""><img src="/images/a.webp" alt="x"><img src="/images/b.webp" alt="x">`;
    const r = LSG.analyser("s", h, new Set(["a.webp"]));
    assert.equal(r.seo.metaDescLength, 133);
    assert.equal(r.images.total, 3);
    assert.equal(r.images.missingCount, 2);
});
test("index : un identifiant prefixe d'un autre ne prend pas ses images", () => {
    const b = p => ({ type: "blob", path: p });
    const ix = LSG.construireIndex(["articles/a-b.html", "articles/a-b-c.html", "images/a-b-c-cover-1.webp", "images/a-b-c-img1-1.webp", "instagram/a-b-c-ig-1.jpg", "data/archive_posts/a-b-c-1700000000.json"].map(b));
    const [x, y] = LSG.enrichir([{ slug: "a-b", image: "https://placehold.co/1" }, { slug: "a-b-c", image: "images/a-b-c-cover-1.webp" }], ix);
    assert.deepEqual([x.coverPending, x.coverCount, x.contentImgCount, x.hasInstagram, x.hasPost], [true, 0, 0, false, false]);
    assert.deepEqual([y.coverCount, y.contentImgCount, y.hasInstagram, y.hasPost], [1, 1, true, true]);
    assert.equal(LSG.verifier([x, y], ix, "").score, 38); // dettes : 1 (couverture) et 0,25 (partage) sur 2 articles
});
test("boutons : chaque action lancee existe dans le robot GitHub", () => {
    const permises = [...workflow.slice(workflow.indexOf("options:"), workflow.indexOf("slug:")).matchAll(/- ([a-z-]+)/g)].map(m => m[1]);
    const lancees = [...page.matchAll(/triggerAction\(&?'([a-z-]+)'/g), ...page.matchAll(/type: '([a-z]+-[a-z-]+)'/g)].map(m => m[1]);
    assert.ok(lancees.length > 3);
    assert.deepEqual(lancees.filter(a => !permises.includes(a)), []);
});
test("admin-data.js est publie avec le site", () => assert.match(lireFichier(".github/workflows/deploy.yml").toString(), /for f in [^\n]*admin-data\.js/));

// ── Page complete dans Chrome ───────────────────────────────
let b, n;
before(async () => { if (chromePresent) { b = await demarrer(); n = await navigateur(); } });
after(async () => { if (n) await n.arreter(); if (b) b.arreter(); });
const opt = { skip: !chromePresent && "Chrome absent" };
const ONGLETS = ["articles", "blog", "generator", "build", "health", "topics", "backups", "runs", "guide", "media", "gallery"];
const texte = (p, s) => p.js(`document.querySelector(${JSON.stringify(s)})?.textContent.trim()`);

for (const [l, h] of [[1440, 900], [375, 812]]) test(`12 onglets a ${l} px : remplis, sans erreur, sans debordement`, opt, async () => {
    const p = await n.page(l, h);
    await p.entrer(b.url, b.etat.motDePasse);
    await p.attendre('document.getElementById("s-health").textContent!=="—"');
    assert.ok(+(await texte(p, "#s-images")).replace(/\D/g, "") > 4000, "images comptees au-dela de 1 000");
    assert.match(await texte(p, "#s-health"), /^([1-9]\d?|100)\s?%$/);
    for (const t of ONGLETS) {
        const t0 = Date.now();
        await p.js(`document.querySelector('[data-tab=${t}]').click()`);
        await p.attendre(`!document.querySelector('#panel-${t} .spinner')`);
        assert.ok(Date.now() - t0 < 5000, `${t} trop lent : ${Date.now() - t0} ms`);
        assert.ok((await p.js(`document.querySelector('#panel-${t}').innerText.length`)) > 60, t + " vide");
        assert.ok((await p.js("document.documentElement.scrollWidth-innerWidth")) <= 0, t + " deborde");
    }
    assert.equal(+(await texte(p, "#articleCount")), 847);
    if (l >= 1440) { // toutes les actions visibles sans faire defiler le tableau
        await p.js(`document.querySelector('[data-tab=articles]').click()`);
        assert.ok(await p.js(`(()=>{const t=document.querySelector("#panel-articles .tbl-wrap");return t.scrollWidth-t.clientWidth})()`) <= 0, "boutons coupes a droite");
        await p.js(`document.querySelector('[data-tab=gallery]').click()`);
    }
    assert.equal(await p.js('document.querySelectorAll("#galleryList .scan-card").length'), 847);
    await p.js('document.querySelector("#galleryList .scan-header").click()');
    assert.ok(await p.js('document.querySelector("#galleryList .gallery-detail").childElementCount') > 0);
    assert.ok(await p.js('document.getElementById("kwTextarea").value.length') > 20000);
    assert.deepEqual(p.erreurs, []);
    await p.fermer();
});
test("une panne du service n'est pas un mauvais mot de passe", opt, async () => {
    const p = await n.page(1200, 800);
    b.etat.panne = { service: true };
    await p.entrer(b.url, b.etat.motDePasse);
    await p.attendre('document.getElementById("loginError").style.display==="block"');
    assert.match(await texte(p, "#loginError"), /Service indisponible/);
    assert.equal(await p.js('JSON.parse(localStorage.getItem("lsg_lockout")||"{}").fails||0'), 0);
    b.etat.panne = null;
    await p.entrer(b.url, "faux");
    await p.attendre('/refus/.test(document.getElementById("loginError").textContent)');
    assert.equal(await p.js('JSON.parse(localStorage.getItem("lsg_lockout")).fails'), 1);
    await p.fermer();
});
test("ancien service : corriger le SEO et supprimer restent bloques", opt, async () => {
    const p = await n.page(1200, 800);
    await p.entrer(b.url, b.etat.motDePasse);
    await p.attendre('document.getElementById("s-health").textContent!=="—"');
    b.etat.journal.ecritures.length = 0;
    await p.js('SERVICE=1;fixSeo("x");askDelete("x");bulkFixSeo()');
    assert.equal(await p.js('document.getElementById("deleteModal").classList.contains("show")'), false);
    assert.equal(b.etat.journal.ecritures.length, 0);
    await p.fermer();
});
test("sauvegarde dont le nom contient une apostrophe : restauration appelee avec le bon nom", opt, async () => {
    const p = await n.page(1200, 800);
    await p.entrer(b.url, b.etat.motDePasse);
    await p.js("document.querySelector('[data-tab=backups]').click()");
    await p.attendre('!!document.querySelector("[data-nom]")');
    await p.js('window.recu=null;window.restoreSnapshot=(t,m)=>{recu=[t,m]};document.querySelector("#snapshotsList [data-nom]").click()');
    assert.deepEqual(await p.js("recu"), ["snapshot-avant-l-ete", "📸 avant-l'été"]);
    await p.fermer();
});
test("ventes TPT : rapport CSV totalise sur place, sans donnee d'acheteur", opt, async () => {
    const p = await n.page(1200, 800);
    await p.entrer(b.url, b.etat.motDePasse);
    const v = await p.js(`totalVentes('Date,Buyer,Product Name,Price,Earnings\\n12/01/2026,"Doe, J","Mazes, Vol. 1",$3.00,$2.40\\n12/02/2026,X,Mazes 2,$3.00,"$1,002.40"\\n')`);
    assert.equal(v.nombre, 2); assert.equal(v.mois["2026-12"].toFixed(2), "1004.80");
    assert.ok(!JSON.stringify(v).includes("Doe"));
    await p.fermer();
});
