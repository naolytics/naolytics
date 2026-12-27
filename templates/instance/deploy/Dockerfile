# L'image du cockpit de {{ENTREPRISE}} — une seule, pour les deux composants :
#   web    : la commande par défaut ci-dessous (bi.server, sur $PORT)
#   worker : `python -m etl.scheduler` (run_command de deploy/app.yaml)
# Construite depuis la RACINE du dépôt : `docker build -f deploy/Dockerfile .`
# La configuration passe par l'environnement du déploiement : aucun .env
# n'entre dans l'image (.dockerignore), aucune base de démonstration non plus.
FROM python:3.11-slim

# PORT est posé ICI, pas seulement par la plateforme : le serveur qui voit
# PORT écoute sur 0.0.0.0 et se sait hors du poste — les comptes y sont la
# porte, comme partout, et le premier compte ne s'y crée que par le lien
# d'ouverture, émis depuis le poste, jamais sur la foi du lieu. Sans PORT,
# un `docker run` sur un autre hébergeur se croirait sur le poste et
# n'écouterait que la boucle locale du conteneur. App Platform pose le sien
# par-dessus ; le worker n'importe jamais bi.server.
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1 PORT=8080
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY core/ core/
COPY bi/ bi/
COPY etl/ etl/
COPY web/ web/
# docs/ n'est pas de la documentation morte : le MCP et le linter de la
# console la LISENT à l'exécution (le brief, les pièges, la méthode). Sans
# elle, le linter tourne à vide et le brief annonce zéro piège.
COPY docs/ docs/
# Le brief du MCP sert CLAUDE.md : absent de l'image, il dirait « (absent) ».
COPY CLAUDE.md AGENTS.md ./
# L'exploitation garantie : la version installée et l'instance attendue (le
# marqueur), LE réglage du châssis, les chiffres de référence. Sans eux, tout
# le dispositif tourne à vide EN SILENCE. Ce sont des fichiers de
# configuration versionnés, pas des secrets.
# Et la clé de licence (versionnée, liée à cette instance), que le cockpit,
# le MCP et les calculs de l'image vérifient sur place, sans réseau. Elle
# s'écrit en MOTIF, `.doctrine-licenc[e]`, qui ne désigne qu'elle : un motif
# qui ne correspond à rien ne fait pas échouer un COPY qui a d'autres
# sources, quand un nom en clair d'un fichier absent fait échouer la
# construction entière. Sans clé, l'image se construit donc quand même —
# le worker, et l'ETL avec lui, se déploie — et le cockpit déployé démarre
# et dit la licence suspendue ; les données restent lisibles.
COPY .doctrine-core.json .doctrine.json calibration.json .doctrine-licenc[e] ./

EXPOSE 8080
# Les en-têtes X-Forwarded-* sont crus de tout proxy (`*`) : celui de la
# plateforme termine HTTPS et n'a pas d'adresse fixe. Un hébergeur dont le
# proxy en a une la pose dans FORWARDED_ALLOW_IPS.
CMD ["sh", "-c", "exec uvicorn bi.server:app --host 0.0.0.0 --port \"${PORT}\" --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-*}\" --no-access-log"]
