// Service de contact : courriel direct, jamais de faux « recu ».  node --test scripts/tests/contact/contact.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../../../workers/contact/index.js", import.meta.url), "utf8");
const worker = (await import("data:text/javascript;base64," + Buffer.from(src).toString("base64"))).default;

const ok = { name: "Essai", email: "a@example.com", subject: "Other", message: "Bonjour\nligne 2" };
const req = (body, method = "POST", origin = "https://littlesmartgenius.com") =>
    new Request("https://contact.littlesmartgenius.com/", { method, headers: { Origin: origin }, body: method === "POST" ? (typeof body === "string" ? body : JSON.stringify(body)) : undefined });
function env(extra = {}) {
    const sent = [];
    return { sent, CONTACT_TO: "boite@example.com", EMAIL: { send: async (m) => { sent.push(m); return { messageId: "1" }; } }, ...extra };
}
function noNetwork(t) {
    const calls = []; const old = globalThis.fetch;
    globalThis.fetch = async (u) => { calls.push(String(u)); return new Response("{}", { status: 200 }); };
    t.after(() => { globalThis.fetch = old; }); return calls;
}

test("message valide : un courriel, reponse au visiteur, aucun appel exterieur", async (t) => {
    const calls = noNetwork(t); const e = env({ MAKECOM_WEBHOOK_URL: "https://make.invalid", MAILERLITE_API_KEY: "x", MAILERLITE_GROUP_ID: "1" });
    const r = await worker.fetch(req(ok), e); const d = await r.json();
    assert.equal(r.status, 200); assert.equal(d.success, true); assert.equal(e.sent.length, 1);
    const m = e.sent[0];
    assert.equal(m.to, "boite@example.com"); assert.equal(m.replyTo, ok.email); assert.equal(m.from.email, "contact@littlesmartgenius.com");
    assert.ok(m.text.includes(ok.message)); assert.deepEqual(calls, []);
});
test("envoi refuse : erreur 502 et adresse de secours, pas de faux recu", async (t) => {
    noNetwork(t); const e = env({ EMAIL: { send: async () => { throw Object.assign(new Error("non"), { code: "E_RECIPIENT_NOT_ALLOWED" }); } } });
    const r = await worker.fetch(req(ok), e); const d = await r.json();
    assert.equal(r.status, 502); assert.equal(d.success, false); assert.match(d.error, /contact@littlesmartgenius\.com/);
});
for (const manque of ["EMAIL", "CONTACT_TO"]) test(`reglage ${manque} absent : erreur`, async (t) => {
    noNetwork(t); const r = await worker.fetch(req(ok), env({ [manque]: undefined })); assert.equal(r.status, 502);
});
test("retours a la ligne retires des en-tetes", async (t) => {
    noNetwork(t); const e = env(); await worker.fetch(req({ ...ok, subject: "x\r\nBcc: z@example.com", name: "n\nm" }), e);
    assert.doesNotMatch(e.sent[0].subject, /[\r\n]/);
});
test("entrees invalides : 400, rien n'est envoye", async (t) => {
    noNetwork(t); const e = env();
    for (const b of ["pas du json", { ...ok, email: "" }, { ...ok, email: "x" }, { ...ok, message: "" }, { ...ok, message: "a".repeat(5001) }, { ...ok, email: { a: 1 } }])
        assert.equal((await worker.fetch(req(b), e)).status, 400);
    assert.equal((await worker.fetch(req(null, "GET"), e)).status, 405); assert.equal(e.sent.length, 0);
});
test("inscription MailerLite seulement si la case est cochee", async (t) => {
    const calls = noNetwork(t); const ml = { MAILERLITE_API_KEY: "x", MAILERLITE_GROUP_ID: "1" };
    await worker.fetch(req(ok), env(ml)); assert.equal(calls.length, 0);
    await worker.fetch(req({ ...ok, subscribe: true }), env(ml)); assert.equal(calls.length, 1);
});
test("origine inconnue : jamais autorisee", async (t) => {
    noNetwork(t); const r = await worker.fetch(req(ok, "POST", "https://ailleurs.example"), env());
    assert.equal(r.headers.get("Access-Control-Allow-Origin"), "https://littlesmartgenius.com");
});
