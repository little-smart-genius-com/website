// node --test scripts/tests/admin/boutons.test.mjs   (environ 4 minutes ; Chrome installe ; ni reseau ni secret)
// Clique chaque commande du tableau de bord avec le service v2, puis avec le service en ligne avant lui (SERVICE_V1=chemin).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { navigateur, chromePresent } from "./banc.mjs";
import { parcourir } from "./parcours.mjs";

let n;
before(async () => { if (chromePresent) n = await navigateur(); });
after(async () => { if (n) await n.arreter(); });

const robot = (action, slug) => new RegExp(`^POST actions/workflows/autoblog\\.yml/dispatches \\{"action":"${action}"${slug ? `,"slug":"[^"]+${slug}"` : ""}\\}$`);
const ATTENDU = [ // [commande, ecritures exactes]
    [/triggerAction\('([a-z-]+)'\)/, m => [robot(m[1])]],
    [/regenImages\(/, () => [robot("fix-images", "")].map(() => /"action":"fix-images","slug":"[^":]+"/)],
    [/regenGalleryImages\(/, () => [robot("fix-images", "::force")]],
    [/regenerateImage\('…','cover'/, () => [/^PUT contents\/images\/.+-cover.*\.webp$/, /^PUT contents\/images\/.+-cover.*-thumb\.webp$/]],
    [/regenerateImage\('…','imgN'/, () => [/^PUT contents\/images\/.+-img\d.*\.webp$/]],
    [/scanTptStore\(/, () => [/^POST actions\/workflows\/scrape-tpt\.yml\/dispatches$/]],
    [/saveKeywords\(/, () => [/^PUT contents\/data\/keywords\.txt$/]],
    [/createSnapshot\(/, () => [/^POST git\/refs$/, /^POST releases$/]],
    [/restoreSnapshot\(/, () => [/^POST git\/refs$/, /^PATCH git\/refs\/heads\/main$/]],
    [/deleteSnapshot\(/, () => [/^DELETE releases\/1$/, /^DELETE git\/refs\/tags\/snapshot-/]],
    [/pushInstagram\(/, () => [/^POST make$/]],
];
const BLOQUES = /fixSeo\(|askDelete\(|bulkFixSeo\(/;

function controler({ resultats, plus }, v1) {
    const defauts = [], noter = (r, m) => defauts.push(`${r.onglet} / ${(r.texte || r.cle).replace(/\s+/g, " ")} : ${m}`);
    assert.ok(resultats.length > 45, "trop peu de commandes trouvees : " + resultats.length);
    for (const r of resultats) {
        if (r.introuvable) { noter(r, "disparue"); continue; }
        if (r.couvert) noter(r, "recouverte");
        if (r.aPart) continue;
        if (r.fonctionAbsente) noter(r, "fonction absente");
        if (r.mort) noter(r, "sans effet");
        if (r.inactif) noter(r, "grisee");
        if (!r.termine) noter(r, "jamais finie");
        if (r.erreurs.length) noter(r, r.erreurs[0]);
        if (r.ecrituresApresAnnuler.length) noter(r, "ecrit apres Annuler");
        const instagramV1 = v1 && /pushInstagram/.test(r.cle); // le service v1 ne lit que 1 000 fichiers Instagram
        if (r.refus.length && !instagramV1) noter(r, "refus du service " + r.refus[0]);
        const erreur = r.messages.find(m => m[0] === "error");
        if (v1 && BLOQUES.test(r.cle)) { if (!/action bloquée/.test(erreur?.[1]) || r.ecritures.length) noter(r, "devrait etre bloquee"); continue; }
        if (erreur && !instagramV1) noter(r, erreur[1]);
        const a = ATTENDU.find(([re]) => re.test(r.cle));
        if (a && !(instagramV1 && r.refus.length)) {
            const veut = a[1](r.cle.match(a[0]));
            if (veut.length !== r.ecritures.length || !veut.every((re, i) => re.test(r.ecritures[i]))) noter(r, "ecritures inattendues " + JSON.stringify(r.ecritures));
        } else if (!a && !BLOQUES.test(r.cle) && r.ecritures.length) noter(r, "ecrit sans le dire " + r.ecritures[0]);
        if (/bulkFixSeo/.test(r.cle)) { const c = +(r.messages.at(-1)[1].match(/^\d+/) || [-1])[0], f = new Set(r.ecritures.filter(e => /^PUT contents\/articles\//.test(e))).size; if (c !== f) noter(r, `annonce ${c} corrections, ${f} faites`); }
    }
    for (const [k, v] of Object.entries(plus)) if (!/^ok/.test(v) && !(v1 && k === "courbeAuClavier")) defauts.push(`${k} : ${v}`);
    assert.deepEqual(defauts, []);
}

const opt = v => ({ skip: !chromePresent ? "Chrome absent" : v });
test("chaque bouton, service v2", opt(false), async () => controler(await parcourir({ n }), false));
test("chaque bouton, service v1", opt(!process.env.SERVICE_V1 && "SERVICE_V1 absent"), async () => controler(await parcourir({ n, service: process.env.SERVICE_V1 }), true));
