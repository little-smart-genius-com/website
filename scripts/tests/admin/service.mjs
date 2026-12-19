// Charge un fichier du service (module ES) et l'execute avec un fetch de remplacement.
import { readFileSync } from "node:fs";
import { fauxFetch, fauxEnv } from "./faux_github.mjs";

export async function chargerService(fichier) {
    const code = readFileSync(fichier, "utf8").replace(/^/, "const fetch = (...a) => globalThis.__fetchEssai(...a);\n");
    return (await import("data:text/javascript;base64," + Buffer.from(code).toString("base64"))).default;
}

export async function appeler(service, requete, motDePasse, options = {}) {
    const ancien = globalThis.__fetchEssai;
    globalThis.__fetchEssai = fauxFetch(options);
    try { return await service.fetch(requete, await fauxEnv(motDePasse)); }
    finally { globalThis.__fetchEssai = ancien; }
}
