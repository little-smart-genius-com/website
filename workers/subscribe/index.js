// ============================================================
// Cloudflare Worker — Newsletter Subscribe Handler
// Replaces: netlify/functions/subscribe.js
//
// Environment variables (set in Cloudflare dashboard):
//   MAILERLITE_API_KEY  — MailerLite API key
//   MAILERLITE_GROUP_ID — MailerLite group ID
// ============================================================

const ML_BASE = "https://connect.mailerlite.com/api";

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

        const email = (data.email || "").trim();
        if (!EMAIL_RE.test(email)) {
            return new Response(JSON.stringify({ error: "Valid email required" }), {
                status: 400, headers: corsHeaders,
            });
        }

        const payload = {
            email,
            groups: [env.MAILERLITE_GROUP_ID],
            ...(data.name && { fields: { name: String(data.name).trim().slice(0, 100) } }),
        };

        const resp = await fetch(`${ML_BASE}/subscribers`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": `Bearer ${env.MAILERLITE_API_KEY}`,
            },
            body: JSON.stringify(payload),
        });

        if (resp.status === 200 || resp.status === 201) {
            return new Response(JSON.stringify({ success: true, message: "You're subscribed! 🎉" }), {
                status: 200, headers: corsHeaders,
            });
        } else if (resp.status === 422) {
            return new Response(JSON.stringify({ success: true, message: "You're already subscribed!" }), {
                status: 200, headers: corsHeaders,
            });
        } else {
            const result = await resp.json().catch(() => ({}));
            console.error("MailerLite error:", resp.status, result);
            return new Response(JSON.stringify({ error: "Subscription failed. Please try again." }), {
                status: 500, headers: corsHeaders,
            });
        }
    },
};
