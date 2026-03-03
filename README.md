# BOFiP MCP Server

Serveur MCP de consultation du **Bulletin Officiel des Finances Publiques** (doctrine fiscale DGFiP).

## Outils exposés

| Outil | Description |
|-------|-------------|
| `bofip_recherche` | Recherche full-text (multi-mots, filtrage par série) |
| `bofip_consulter_boi` | Contenu d'un BOI par identifiant |
| `bofip_lister_series` | Inventaire des séries avec volumétrie |
| `bofip_recents` | Publications récentes (veille doctrinale) |

## Source

- **API** : data.economie.gouv.fr — dataset `bofip-vigueur`
- **Licence** : Licence Ouverte 2.0 (Etalab)
- **Aucune clé API requise**

## Déploiement sur Render (gratuit)

### 1. Créer un repo GitHub

```bash
cd bofip-mcp
git init
git add .
git commit -m "BOFiP MCP server"
git remote add origin https://github.com/VOTRE_USER/bofip-mcp.git
git push -u origin main
```

### 2. Déployer sur Render

1. Aller sur [render.com](https://render.com) → **New** → **Web Service**
2. Connecter le repo GitHub `bofip-mcp`
3. Configurer :
   - **Name** : `bofip-mcp`
   - **Runtime** : Docker
   - **Instance Type** : Free
4. **Deploy**

### 3. Connecter à claude.ai

1. **Settings** → **Integrations** → **Add integration**
2. URL MCP : `https://bofip-mcp.onrender.com/mcp`
3. Tester dans une conversation : *"Recherche BOFiP sur les plus-values immobilières"*

## Limitations Render free tier

- **Cold start** : ~30s après 15 min d'inactivité
- **750h/mois** : largement suffisant pour un usage personnel
- Pas de variable d'environnement requise

## Test local

```bash
pip install httpx pydantic "mcp[cli]>=1.9.0"
python server.py
# → http://localhost:8000/mcp
```

## Notes techniques

- **Accents** : normalisés automatiquement (l'API Opendatasoft rejette les caractères accentués dans `search()`)
- **Multi-mots** : chaque mot est recherché séparément puis combiné avec `AND`
- **API v2.1** : utilise `group_by` sur `/records` (l'endpoint `/aggregates` est supprimé)
