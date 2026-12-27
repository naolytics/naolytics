"""L'ETL de {{ENTREPRISE}} — les sources répliquées dans l'entrepôt.

Local à l'instance. Vide tant qu'aucune source n'est branchée ;
l'étape 3 de l'installation y ajoute un extracteur par source
(`etl/sync_<source>.py`, copié d'un modèle de `etl/modeles/`), déclaré
dans le worker (`etl/scheduler.py`), qui tourne en ligne depuis l'étape 2.
"""
