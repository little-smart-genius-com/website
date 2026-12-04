"""Modele DeepSeek du site (API au format OpenAI, https://api.deepseek.com).

DeepSeek a retire les noms de modele `deepseek-chat` et `deepseek-reasoner` (journal des changements
du 2026-04-24 : arret annonce pour le 2026-07-24). Depuis, chaque appel de l'autoblog echouait et
aucun article n'etait publie (dernier article : 2026-08-17). Ces deux noms pointaient vers le mode
sans reflexion et le mode reflexion du modele Flash : on garde ce partage avec `deepseek-flash` et le
parametre `thinking` (reflexion activee par defaut chez DeepSeek, donc toujours explicite ici).
Le nom se change sans toucher au code par la variable d'environnement DEEPSEEK_MODEL.
"""

import os

DEEPSEEK_MODEL = (os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip()

# Sens des codes d'erreur publies par DeepSeek (page « Error Codes » de la documentation).
HTTP_SENS = {
    400: "requete refusee (nom de modele ou format)",
    401: "cle API refusee",
    402: "solde DeepSeek insuffisant",
    422: "parametres invalides",
    429: "limite de debit atteinte",
    500: "erreur du serveur DeepSeek",
    503: "serveur DeepSeek surcharge",
}


def payload_model(thinking: bool) -> dict:
    """Champs `model` et `thinking` d'une requete chat/completions."""
    return {"model": DEEPSEEK_MODEL, "thinking": {"type": "enabled" if thinking else "disabled"}}


def resume_erreur_http(status: int) -> str:
    """Resume publiable d'une erreur HTTP : le code et son sens, jamais le corps de la reponse
    (il peut citer une partie de la cle)."""
    return f"HTTP {status} ({HTTP_SENS.get(status, 'erreur inattendue')})"
