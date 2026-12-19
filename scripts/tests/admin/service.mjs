// Charge un fichier du service (module ES) et l'execute avec un fetch de remplacement, propre a chaque requete.
import { readFileSync } from "node:fs";
import { AsyncLocalStorage } from "node:async_hooks";
import { fauxFetch, fauxEnv } from "./faux_github.mjs";

const reseau = globalThis.__reseauEssai = new AsyncLocalStorage();

export async function chargerService(fichier) {
    const code = "const fetch = (...a) => globalThis.__reseauEssai.getStore()(...a);\n" + readFileSync(fichier, "utf8");
    return (await import("data:text/javascript;base64," + Buffer.from(code).toString("base64"))).default;
}

export const appeler = (service, requete, motDePasse, options = {}) =>
    reseau.run(fauxFetch(options), async () => service.fetch(requete, await fauxEnv(motDePasse)));
