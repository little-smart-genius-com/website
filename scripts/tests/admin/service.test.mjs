// node --test scripts/tests/admin/service.test.mjs   (faux GitHub, aucune ecriture reelle)
import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { RACINE, lireFichier } from "./faux_github.mjs";
import { chargerService, appeler } from "./service.mjs";

const s = await chargerService(path.join(RACINE, "workers/admin-api/index.js"));
const ARTICLES = JSON.parse(lireFichier("articles.json")).articles;
async function go(action, params = {}, method = "GET", options = {}) {
    const journal = { ecritures: [], appels: [] }, u = new URL("https://x.test/?action=" + action);
    if (method === "GET") for (const k in params) u.searchParams.set(k, params[k]);
    const r = await appeler(s, new Request(u, { method, headers: { Authorization: "Bearer essai" }, body: method === "GET" ? undefined : JSON.stringify(params) }), "essai", { journal, ...options });
    return { statut: r.status, j: await r.json(), ecritures: journal.ecritures, appels: journal.appels.length };
}
const ecrit = e => Buffer.from(e.corps.content, "base64").toString("utf8");
const abime = t => (t.match(/[âÃð][\u0080-\u00bf]/g) || []).length;

test("sans mot de passe : refus", async () => assert.equal((await s.fetch(new Request("https://x.test/?action=stats"), { ADMIN_PASSWORD: "a" })).status, 401));
test("statistiques : plus de 1 000 fichiers, version annoncee", async () => {
    const { statut, j } = await go("stats");
    assert.equal(statut, 200); assert.equal(j.apiVersion, 2); assert.ok(j.images > 4000); assert.ok(j.posts > 800); assert.equal(j.analytics.month.visitors, 1284);
});
test("articles : titres lisibles, couvertures retrouvees", async () => {
    const { j } = await go("articles");
    assert.equal(j.total, ARTICLES.length);
    assert.equal(abime(JSON.stringify(j)), 0);
    assert.equal(j.articles.filter(a => a.coverCount).length, ARTICLES.filter(a => !/placehold/.test(a.image)).length);
});
test("corriger le SEO : seules les balises visees changent, le texte reste intact", async () => {
    let n = 0;
    for (const a of ARTICLES) {
        const avant = lireFichier(`articles/${a.slug}.html`).toString("utf8");
        const { statut, j, ecritures } = await go("fix-seo", { slug: a.slug });
        assert.equal(statut, 200, j.error);
        if (!ecritures.length) continue;
        n++;
        const apres = ecrit(ecritures[0]), nu = t => t.replace(/<title>[^<]*<\/title>/i, "").replace(/<meta\s+name="description"[^>]*>/i, "").replace(/<(\/?)h[12]/gi, "<$1h");
        assert.equal(nu(apres), nu(avant), a.slug);
    }
    const corrigeables = ARTICLES.filter(a => { const t = lireFichier(`articles/${a.slug}.html`).toString().match(/<title>([^<]*)</)[1]; return t.length > 65 && t.replace(/ \| Little Smart Genius$/, "").length <= 65; }).length;
    assert.ok(n >= corrigeables, `${n} corriges, ${corrigeables} titres corrigeables`);
});
test("ecriture refusee par GitHub : erreur annoncee", async () => {


    const refus = await go("save-keywords", { content: "x" }, "POST", { panne: u => u.includes("keywords") });
    assert.equal(refus.statut, 500);
    const r = await go("delete", { slug: "article-inconnu" }, "DELETE");
    assert.equal(r.statut, 500); assert.equal(r.ecritures.length, 0);
});
test("supprimer : jamais les fichiers d'un article au nom voisin, accents gardes", async () => {
    const court = ARTICLES.find(a => ARTICLES.some(o => o.slug !== a.slug && o.slug.startsWith(a.slug))).slug;
    const voisins = ARTICLES.filter(o => o.slug !== court && o.slug.startsWith(court)).map(o => o.slug);
    const { statut, j, ecritures, appels } = await go("delete", { slug: court }, "DELETE");
    assert.equal(statut, 200, j.error); assert.deepEqual(j.errors, []); assert.ok(appels <= 50, "sous-requetes : " + appels);
    for (const e of ecritures.filter(e => e.methode === "DELETE")) assert.ok(!voisins.some(v => e.chemin.includes(v)), e.chemin);
    const aj = ecritures.find(e => e.chemin === "contents/articles.json");
    assert.equal(abime(ecrit(aj)), 0); assert.equal(JSON.parse(ecrit(aj)).articles.length, ARTICLES.length - 1);
    const sm = ecritures.find(e => e.chemin === "contents/sitemap.xml");
    if (sm) for (const v of voisins) assert.equal(ecrit(sm).includes(`/articles/${v}.html`), lireFichier("sitemap.xml").toString().includes(`/articles/${v}.html`));
});
test("robot : action retiree refusee, action permise envoyee", async () => {
    assert.equal((await go("generate", { type: "generate-batch" }, "POST")).statut, 500);
    const r = await go("generate", { type: "build-site" }, "POST");
    assert.equal(r.statut, 200); assert.equal(r.ecritures[0].corps.inputs.action, "build-site");
});
test("analyse par lots de 40, dans la limite de sous-requetes", async () => {
    const { j, appels } = await go("deep-scan", { offset: 40 });
    assert.equal(j.scanned, 40); assert.equal(j.nextOffset, 80); assert.ok(appels <= 50); assert.equal(j.articles.filter(a => a.error).length, 0);
});
test("trafic detaille : 30 jours, pages, clics vers TPT", async () => {
    const { j } = await go("traffic");
    assert.equal(j.days.length, 30); assert.match(j.days[0].date, /^\d{4}-\d\d-\d\d$/); assert.equal(j.tptClicks, 64); assert.ok(j.pages.length);
});
test("sujets et mots-cles", async () => {
    const { j } = await go("topics");
    assert.equal(j.remaining.keywordCount, 73); assert.ok(j.allProducts.length > 50);
    const r = await go("save-keywords", { content: encodeURIComponent("été — à l'école") }, "POST");
    assert.equal(ecrit(r.ecritures[0]), "été — à l'école");
});
test("restaurer : sans sauvegarde de securite, le site n'est pas touche", async () => {
    const r = await go("restore-snapshot", { tag: "snapshot-avant-l-ete" }, "GET", { panne: u => u.endsWith("/git/refs") });
    assert.equal(r.statut, 500); assert.match(r.j.error, /rien n'a changé/); assert.equal(r.ecritures.length, 0);
    const ok = await go("restore-snapshot", { tag: "snapshot-avant-l-ete" });
    assert.deepEqual(ok.ecritures.map(e => e.methode + " " + e.chemin), ["POST git/refs", "PATCH git/refs/heads/main"]);
});
test("supprimer une sauvegarde : un echec de GitHub est annonce", async () => {
    const r = await go("delete-snapshot", { tag: "snapshot-avant-l-ete" }, "GET", { panne: u => /\/releases\/1$/.test(u) });
    assert.equal(r.statut, 500); assert.match(r.j.error, /non supprimée/);
});
