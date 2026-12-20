// ============================================================
// Cloudflare Worker : formulaire de contact, V3 (20/12/2026)
//
// Le message part par courriel, directement par Cloudflare (liaison send_email),
// vers la boite de la boutique. Make et le secours MailerLite sont retires :
// aucun des deux n'envoyait de courriel, et le visiteur lisait quand meme « recu ».
//
// Regle : « Message received » seulement si Cloudflare a accepte le courriel.
// Sinon, erreur claire avec l'adresse contact@littlesmartgenius.com.
//
// Reglages (tableau de bord Cloudflare) :
//   EMAIL                 liaison « Send email »
//   CONTACT_TO            boite de destination (adresse verifiee dans Email Routing)
//   MAILERLITE_API_KEY, MAILERLITE_GROUP_ID : inscription, seulement si la case est cochee
// ============================================================

const ML_BASE = "https://connect.mailerlite.com/api";
const CONTACT_ADDRESS = "contact@littlesmartgenius.com";

const corsHeaders = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Content-Type": "application/json",
};

// ── SEC-07/08 (2026-11-28) : origines autorisees, limite de debit et Turnstile (actifs seulement si configures) ──
const ALLOWED_ORIGINS = ["https://littlesmartgenius.com", "https://www.littlesmartgenius.com"];
const EMAIL_RE = /^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,63}$/;

function corsFor(request) {
    const origin = request.headers.get("Origin") || "";
    return { ...corsHeaders, "Access-Control-Allow-Origin": ALLOWED_ORIGINS.includes(origin) ? origin : ALLOWED_ORIGINS[0], "Vary": "Origin" };
}

// Renvoie null si la requete passe, sinon { status, error }.
// RATE_LIMITER : liaison de limitation de debit Workers (a declarer dans wrangler.toml au redeploiement).
// TURNSTILE_SECRET : secret Turnstile (a definir seulement apres avoir ajoute le widget aux formulaires).
async function guard(request, env, data) {
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (env.RATE_LIMITER) {
        const { success } = await env.RATE_LIMITER.limit({ key: ip });
        if (!success) return { status: 429, error: "Too many requests. Please try again later." };
    }
    if (env.TURNSTILE_SECRET) {
        const form = new FormData();
        form.append("secret", env.TURNSTILE_SECRET);
        form.append("response", String(data["cf-turnstile-response"] || data.turnstileToken || ""));
        form.append("remoteip", ip);
        const r = await fetch("https://challenges.cloudflare.com/turnstile/v0/siteverify", { method: "POST", body: form });
        const out = await r.json().catch(() => ({}));
        if (!out.success) return { status: 403, error: "Verification failed. Please reload the page and try again." };
    }
    return null;
}

export default {
    async fetch(request, env) {
        const corsHeaders = corsFor(request);
        // Handle CORS preflight
        if (request.method === "OPTIONS") {
            return new Response(null, { status: 204, headers: corsHeaders });
        }

        if (request.method !== "POST") {
            return new Response(JSON.stringify({ error: "Method not allowed" }), {
                status: 405, headers: corsHeaders,
            });
        }

        let data;
        try {
            data = await request.json();
        } catch {
            return new Response(JSON.stringify({ error: "Invalid JSON" }), {
                status: 400, headers: corsHeaders,
            });
        }
        const blocked = await guard(request, env, data);
        if (blocked) {
            return new Response(JSON.stringify({ error: blocked.error }), {
                status: blocked.status, headers: corsHeaders,
            });
        }

        const email = String(data.email || "").trim();
        const name = oneLine(data.name, 100);
        const subject = oneLine(data.subject, 150) || "Contact from littlesmartgenius.com";
        const message = String(data.message || "").trim();

        if (!email || !message) {
            return new Response(JSON.stringify({ error: "Email and message are required" }), {
                status: 400, headers: corsHeaders,
            });
        }
        if (!EMAIL_RE.test(email)) {
            return new Response(JSON.stringify({ error: "Valid email required" }), {
                status: 400, headers: corsHeaders,
            });
        }
        if (message.length > 5000) {
            return new Response(JSON.stringify({ error: "Message is too long (5000 characters max)" }), {
                status: 400, headers: corsHeaders,
            });
        }

        // ── Step 1: Add subscriber to MailerLite with contact info ──
        // SEC-08 : inscription a la liste seulement avec une case cochee (subscribe === true)
        if (data.subscribe === true && env.MAILERLITE_API_KEY && env.MAILERLITE_GROUP_ID) {
            try {
                const mlResp = await fetch(`${ML_BASE}/subscribers`, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "Authorization": `Bearer ${env.MAILERLITE_API_KEY}`,
                    },
                    body: JSON.stringify({
                        email,
                        groups: [env.MAILERLITE_GROUP_ID],
                        fields: {
                            name: name || "Anonymous",
                            last_name: "",
                            company: `[CONTACT] ${subject}`,
                            // Store message in a custom field with preserved newlines
                            contact_message: `Sujet : ${subject}\n\nMessage :\n${message}`.substring(0, 500),
                        },
                        status: "active",
                    }),
                });

                const mlData = await mlResp.json();
                if (mlResp.ok || mlResp.status === 200 || mlResp.status === 201) {
                    console.log("MailerLite subscriber added/updated:", mlData.data?.id);
                } else {
                    console.error("MailerLite error:", JSON.stringify(mlData));
                }
            } catch (e) {
                console.error("MailerLite exception:", e.message);
            }
        }

        // ── Step 2: courriel direct vers la boite de la boutique ──
        if (!env.EMAIL || !env.CONTACT_TO) {
            console.error("Contact: EMAIL binding or CONTACT_TO missing");
            return failure(corsHeaders);
        }
        try {
            const sent = await env.EMAIL.send({
                to: env.CONTACT_TO,
                from: { email: CONTACT_ADDRESS, name: "Little Smart Genius (site)" },
                replyTo: email,
                subject: `[Contact] ${subject}`,
                text: `Nom : ${name || "(non indiqué)"}\nCourriel : ${email}\nSujet : ${subject}\nDate : ${new Date().toISOString()}\n\n${message}\n\n--\nEnvoyé depuis la page Contact de littlesmartgenius.com. « Répondre » écrit directement au visiteur.`,
            });
            console.log("Contact email accepted:", sent && sent.messageId);
        } catch (e) {
            // Ni le message ni l'adresse du visiteur dans les journaux
            console.error("Contact email failed:", e.code, e.message);
            return failure(corsHeaders);
        }

        return new Response(JSON.stringify({
            success: true,
            message: "Message received! We'll reply within 24h. 💛",
        }), { status: 200, headers: corsHeaders });
    },
};

// Une seule ligne : aucun retour chariot ne peut entrer dans les en-tetes du courriel
function oneLine(value, max) {
    return String(value || "").replace(/[\u0000-\u001f\u007f\u2028\u2029]+/g, " ").trim().slice(0, max);
}

function failure(headers) {
    return new Response(JSON.stringify({
        success: false,
        error: `Sorry, your message could not be sent. Please email us at ${CONTACT_ADDRESS}.`,
    }), { status: 502, headers });
}
