"""
BOFiP MCP Server — Doctrine fiscale DGFiP
==========================================
Serveur MCP (streamable-http) exposant 4 outils de consultation
du Bulletin Officiel des Finances Publiques via l'API Opendatasoft v2.1.

Source : data.economie.gouv.fr/explore/dataset/bofip-vigueur
Licence : Licence Ouverte 2.0 (Etalab)

Déploiement : Render free tier (authless → compatible claude.ai)
Aucune variable d'environnement requise.
"""

import json
import os
import unicodedata
from datetime import datetime, timedelta
from typing import Optional

import httpx
from pydantic import BaseModel, Field, ConfigDict
from mcp.server.fastmcp import FastMCP

# ══════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════

PORT = int(os.environ.get("PORT", 8000))
BOFIP_API = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/bofip-vigueur"
TIMEOUT = 30.0

BOFIP_SERIES = {
    "IR": "Impôt sur le revenu",
    "IS": "Impôt sur les sociétés",
    "TVA": "Taxe sur la valeur ajoutée",
    "IF": "Impôts sur la fortune / IFI",
    "CF": "Contrôle fiscal",
    "CTX": "Contentieux",
    "RPPM": "Revenus et profits du patrimoine mobilier",
    "PAT": "Patrimoine",
    "RES": "Rescrits",
    "ENR": "Enregistrement",
    "RFPI": "Revenus fonciers et plus-values immobilières",
    "ANNX": "Annexes",
    "DJC": "Dispositions juridiques communes",
    "TCA": "Taxes sur le chiffre d'affaires",
    "BIC": "Bénéfices industriels et commerciaux",
    "BNC": "Bénéfices non commerciaux",
    "BA": "Bénéfices agricoles",
}

# ══════════════════════════════════════════════════════════════
# SERVER INIT
# ══════════════════════════════════════════════════════════════

mcp = FastMCP(
    "bofip_mcp",
    instructions=(
        "Serveur MCP de consultation du BOFiP — Bulletin Officiel des Finances Publiques.\n"
        "Doctrine fiscale DGFiP en vigueur : IR, IS, TVA, IFI, RPPM, plus-values, "
        "enregistrement, contrôle fiscal, rescrits, BIC, BNC, BA.\n\n"
        "Outils disponibles :\n"
        "- bofip_recherche : recherche full-text dans la doctrine\n"
        "- bofip_consulter_boi : lire le contenu d'un BOI spécifique\n"
        "- bofip_lister_series : inventaire des séries avec volumétrie\n"
        "- bofip_recents : veille doctrinale (publications récentes)\n\n"
        "Source : data.economie.gouv.fr — Licence Ouverte 2.0"
    ),
    host="0.0.0.0",
    port=PORT,
)

# ══════════════════════════════════════════════════════════════
# UTILITIES
# ══════════════════════════════════════════════════════════════

def _strip_accents(text: str) -> str:
    """Retire les accents pour compatibilité API Opendatasoft search().
    
    L'API search() de data.economie.gouv.fr rejette les caractères accentués
    et retourne 0 résultat. La normalisation NFKD → ASCII résout le problème.
    """
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


async def _http_get(url: str, params: dict | None = None) -> dict:
    """GET request vers l'API Opendatasoft avec gestion d'erreurs."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        resp = await client.get(url, params=params)
        if resp.status_code == 404:
            return {"error": "Ressource non trouvée (404)."}
        if resp.status_code == 429:
            return {"error": "Limite de requêtes atteinte. Réessayez dans quelques secondes."}
        if resp.status_code >= 400:
            return {"error": f"Erreur HTTP {resp.status_code}: {resp.text[:300]}"}
        return resp.json()


def _json_response(data: dict) -> str:
    """Serialize response as JSON string."""
    return json.dumps(data, ensure_ascii=False, indent=2)


def _format_record(r: dict, include_contenu: bool = False) -> dict:
    """Formate un enregistrement BOFiP pour la réponse."""
    out = {
        "identifiant": r.get("identifiant_juridique", "N/A"),
        "titre": r.get("titre", ""),
        "serie": r.get("serie", ""),
        "division": r.get("division", ""),
        "validite": r.get("debut_de_validite", ""),
        "lien": r.get("permalien", ""),
    }
    if include_contenu and r.get("contenu"):
        c = r["contenu"]
        out["contenu"] = c[:4000] + "..." if len(c) > 4000 else c
    return out


# ══════════════════════════════════════════════════════════════
# TOOL 1 — Recherche full-text
# ══════════════════════════════════════════════════════════════

class RechercheBofipInput(BaseModel):
    """Recherche full-text dans le BOFiP."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    mots_cles: str = Field(
        ..., min_length=2, max_length=200,
        description="Mots-clés (ex: 'plus-value immobilière', 'apport-cession 150-0 B ter')",
    )
    serie: Optional[str] = Field(
        default=None,
        description="Filtrer par série (ex: 'IR', 'IS', 'RPPM', 'RFPI', 'PAT'). Vide = toutes.",
    )
    limit: Optional[int] = Field(default=10, ge=1, le=50)


@mcp.tool(
    name="bofip_recherche",
    annotations={
        "title": "Recherche dans le BOFiP (doctrine fiscale)",
        "readOnlyHint": True, "destructiveHint": False,
        "idempotentHint": True, "openWorldHint": True,
    },
)
async def bofip_recherche(params: RechercheBofipInput) -> str:
    """Recherche full-text dans la doctrine fiscale BOFiP en vigueur.

    Source : dataset bofip-vigueur sur data.economie.gouv.fr (Licence Ouverte 2.0).
    Les accents sont automatiquement normalisés pour la compatibilité API.

    Args:
        params: Mots-clés, série optionnelle, limite.

    Returns:
        str: BOI correspondants avec identifiant, titre, série et permalien.
    """
    # Normaliser : retirer accents, découper en mots, chaîner avec AND
    # L'API search() ne supporte qu'un seul terme par appel
    clean = _strip_accents(params.mots_cles).replace("'", "\\'")
    tokens = [t.strip() for t in clean.split() if len(t.strip()) >= 2]
    if not tokens:
        return _json_response({"error": "Mots-clés trop courts ou vides."})
    where = " AND ".join(f"search(contenu, '{t}')" for t in tokens)
    if params.serie:
        where += f" AND serie='{params.serie.upper()}'"

    data = await _http_get(f"{BOFIP_API}/records", {
        "where": where,
        "limit": params.limit,
        "select": "identifiant_juridique,titre,serie,division,debut_de_validite,permalien",
    })
    if "error" in data:
        return _json_response(data)

    results = [_format_record(r) for r in data.get("results", [])]
    return _json_response({
        "recherche": params.mots_cles,
        "total_count": data.get("total_count", 0),
        "returned": len(results),
        "results": results,
    })


# ══════════════════════════════════════════════════════════════
# TOOL 2 — Consulter un BOI par identifiant
# ══════════════════════════════════════════════════════════════

class ConsulterBoiInput(BaseModel):
    """Consulter un BOI par identifiant."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    identifiant: str = Field(
        ..., min_length=5, max_length=80,
        description="Identifiant du BOI (ex: 'BOI-IR-PAS-10', 'BOI-RPPM-PVBMI-30-10-60')",
    )


@mcp.tool(
    name="bofip_consulter_boi",
    annotations={
        "title": "Consulter un BOI par identifiant",
        "readOnlyHint": True, "destructiveHint": False,
        "idempotentHint": True, "openWorldHint": True,
    },
)
async def bofip_consulter_boi(params: ConsulterBoiInput) -> str:
    """Récupère le contenu d'un BOI spécifique par son identifiant juridique.

    Args:
        params: Identifiant du BOI.

    Returns:
        str: Contenu du BOI (tronqué à 4000 car.) avec métadonnées.
    """
    data = await _http_get(f"{BOFIP_API}/records", {
        "where": f"identifiant_juridique='{params.identifiant.upper()}'",
        "select": "identifiant_juridique,titre,contenu,serie,debut_de_validite,permalien",
        "limit": 1,
    })
    if "error" in data:
        return _json_response(data)

    results = data.get("results", [])
    if not results:
        return _json_response({
            "error": f"BOI '{params.identifiant}' non trouvé. Vérifiez l'identifiant."
        })
    return _json_response(_format_record(results[0], include_contenu=True))


# ══════════════════════════════════════════════════════════════
# TOOL 3 — Lister les séries
# ══════════════════════════════════════════════════════════════

@mcp.tool(
    name="bofip_lister_series",
    annotations={
        "title": "Lister les séries BOFiP",
        "readOnlyHint": True, "destructiveHint": False,
        "idempotentHint": True, "openWorldHint": False,
    },
)
async def bofip_lister_series() -> str:
    """Liste les séries fiscales BOFiP avec nombre de documents par série.

    Returns:
        str: Séries avec code, libellé et nombre de documents.
    """
    # API v2.1 : /aggregates supprimé → group_by sur /records
    data = await _http_get(f"{BOFIP_API}/records", {
        "select": "serie, count(*) as nb",
        "group_by": "serie",
        "order_by": "nb DESC",
        "limit": 30,
    })
    if "error" in data:
        return _json_response(data)

    series = [{
        "code": r.get("serie", ""),
        "libelle": BOFIP_SERIES.get(r.get("serie", ""), ""),
        "nb_documents": r.get("nb", 0),
    } for r in data.get("results", [])]
    return _json_response({"series": series})


# ══════════════════════════════════════════════════════════════
# TOOL 4 — Publications récentes
# ══════════════════════════════════════════════════════════════

class BofipRecentsInput(BaseModel):
    """Publications BOFiP récentes."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    depuis: Optional[str] = Field(
        default=None,
        description="Date début AAAA-MM-JJ (défaut: 90 derniers jours)",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    limit: Optional[int] = Field(default=20, ge=1, le=50)


@mcp.tool(
    name="bofip_recents",
    annotations={
        "title": "Publications BOFiP récentes (veille doctrinale)",
        "readOnlyHint": True, "destructiveHint": False,
        "idempotentHint": True, "openWorldHint": True,
    },
)
async def bofip_recents(params: BofipRecentsInput) -> str:
    """Récupère les BOI publiés ou mis à jour récemment.

    Utile pour la veille fiscale : nouvelles doctrines, rescrits, mises à jour.

    Args:
        params: Date de début optionnelle et limite.

    Returns:
        str: BOI récents triés par date décroissante.
    """
    depuis = params.depuis or (datetime.now() - timedelta(days=90)).strftime("%Y-%m-%d")
    data = await _http_get(f"{BOFIP_API}/records", {
        "where": f"debut_de_validite>='{depuis}'",
        "limit": params.limit,
        "select": "identifiant_juridique,titre,serie,debut_de_validite,permalien",
        "order_by": "debut_de_validite DESC",
    })
    if "error" in data:
        return _json_response(data)

    results = [_format_record(r) for r in data.get("results", [])]
    return _json_response({
        "depuis": depuis,
        "total_count": data.get("total_count", 0),
        "returned": len(results),
        "results": results,
    })


# ══════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print(f"🚀 BOFiP MCP Server — démarrage sur port {PORT}")
    print(f"   Endpoint : http://0.0.0.0:{PORT}/mcp")
    print(f"   Source : data.economie.gouv.fr/bofip-vigueur")
    print(f"   Outils : 4 (recherche, consulter, séries, récents)")
    mcp.run(transport="streamable-http")
