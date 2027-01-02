# Circuit COPR commun — préparation

Le dépôt stable commun pdenams/applications contient KDE 1.3.0-4 et GNOME 1.0.8-3 déjà qualifiés. Le circuit historique reste intact pendant cette préparation. Ce changement ne publie aucune révision.

Le webhook COPR amont filtre actuellement les pushes par suffixe de committish et traite séparément les tags : cette logique ne garantit pas la barrière stricte de branche et de version souhaitée. Le circuit commun conserve donc le mode upload explicite, sans webhook automatique ni secret dans les journaux.

Lors d'un blocage, laisser les paquets existants disponibles. Une révision identique, inférieure, une RC, un build actif, une réponse API incomplète ou une identité de paquet ambiguë interdisent la publication. La vérification finale du véritable SRPM et des deux chroots doit rester obligatoire. Les autres dépôts et testing restent inchangés.

## Circuit explicite retenu (en qualification)

Le dépôt commun reste de type upload ; le webhook COPR n’est pas utilisé. La variable `COPR_COMMON_ENABLED` reste désactivée jusqu’à qualification. Une branche `publication-commun` représente uniquement le dernier commit dont la publication est vérifiée (ou le point de départ de migration), jamais une simple intention. Après les contrôles obligatoires du commit exact de main et la vérification du plancher RPM réel, le workflow construit un SRPM Fedora 45 dans un conteneur jetable à partir d’un clone propre du commit. L’artefact `srpm-copr-commun-qualifie` contient le SRPM, SHA256SUMS et publication.json ; il ne publie rien et ne modifie aucune ref. Le préparateur est également éprouvé sans publication sur les PR.

Le soumissionnaire autorisé vérifie à nouveau main, les qualifications, l’identité de l’artefact et le plancher immédiatement avant une soumission explicite dans pdenams/applications (deux chroots, réseau désactivé). N’effectuer aucune soumission pour un commit périmé, une version égale/inférieure ou un build actif. Une fois les deux chroots réussis, vérifier les RPM signés des deux cibles et l’identité complète des SRPM par rapport à ce commit. COPR redirige désormais les RPM publics vers le dépôt Red Hat Pulp par NEVRA ; contrôler le chemin exact et exiger un seul build correspondant avant et après lecture. Avancer seulement ensuite la ref `publication-commun` vers le commit effectivement distribué. Les anciens dépôts restent utilisables. Aucune nouvelle publication effectuée dans cette qualification.
