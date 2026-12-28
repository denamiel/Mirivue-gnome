# Audit GNOME — série 1.0.7

Base main et v1.0.6 identiques (3f6f8273a1b3fbd26c04523cd0ba384225cad631).
Chaque fichier régulier de l’archive source GitHub 1.0.6 (SHA256
3cb2ffd3faabd2e9bbed714bf91ba16909a1d44d647adfadeea111137cb82157)
correspond à la copie Git. La branche codex/publication-gnome-1-0-6
(f4ce911) contient le workflow de publication stable, à laisser intact.
Les Releases v1.0.6 et v1.0.6-rc.1 listent chacune Arch any, Fedora
44/45 noarch, Debian/Ubuntu all, sources et sommes. Cette RC précède
la stable. La présence sur GitHub ne garantit pas la disponibilité en dépôt.

| Priorité | Composant et décision | Risque | Complexité |
|---|---|---|---|
| P0 | core/gio_backend et trash, conserver les opérations GIO, les contrôles de remplacement et l’annulation de Mirivue. Rejouer les interruptions GVfs avant diffusion. | perte de données | élevée |
| P1 | preview.Thumbnails, remplacer la reconstruction du chemin XDG et la comparaison de dates du PNG par la validation GIO. Garder DesktopThumbnailFactory et les rendus locaux en secours. | aperçu périmé | faible |
| P1 | pane et app, conserver Gtk.MultiSelection, Gio.Menu, accélérateurs Alt et Ctrl, vérifier le panneau actif lors des changements de dossier et de sélection. | action sur le mauvais panneau | moyenne |
| P1 | navigation, places et arbre, conserver la navigation indépendante et les emplacements GIO. Évaluer Gtk.TreeListModel sur les grands dossiers avant toute migration. | latence distante | élevée |
| P2 | preview, conserver Gtk.MediaFile, Poppler et le plein écran spécifique. Garder les contrôles de sécurité de core/archive_backend, hors périmètre des widgets GTK. | régression média ou extraction | élevée |

L’[API Nautilus](https://gnome.pages.gitlab.gnome.org/nautilus/) expose
des extensions. Ses vues et son moteur interne de copie ne sont pas des
widgets publics à intégrer. La coordination des deux panneaux reste dans Mirivue.
Pour le cache partagé, demander ensemble [le chemin](https://docs.gtk.org/gio/const.FILE_ATTRIBUTE_THUMBNAIL_PATH.html)
et [la validité](https://docs.gtk.org/gio/const.FILE_ATTRIBUTE_THUMBNAIL_IS_VALID.html)
sur le worker existant. Un attribut absent ou une erreur vaut un échec de cache.

## Double panneau

Le rappel de Gio.FileMonitor et la fin des transferts rouvraient les vues
distantes via open_remote, ce qui activait successivement les panneaux.
Ces deux appels demandent désormais un rechargement sans activation. La
navigation explicite conserve le comportement initial. Le test GTK crée un
fichier dans le dossier surveillé à droite et vérifie que la gauche reste
active après réception de l’événement et rechargement de Gtk.DirectoryList.

## Navigation et sélection après la première RC

Dans app.py, Emplacements réunit les signets et volumes GIO. Les deux
panneaux affichent des listes ou grilles de dossiers. Il n’existe pas d’arbre
dépliable dans cette barre. Le [modèle amont de Nautilus](https://gitlab.gnome.org/GNOME/nautilus/-/blob/main/src/nautilus-view-model.c)
utilise [Gtk.TreeListModel](https://docs.gtk.org/gtk4/class.TreeListModel.html)
pour les enfants à la demande. Ce modèle public serait adapté à une vue
hiérarchique. Son adoption imposerait de traiter Gtk.TreeListRow dans les
tris, la sélection, les déplacements et le calcul du dossier de destination.
Risque élevé, complexité élevée. Aucun arbre artificiel n’a été ajouté et
les mesures ci-dessous ne valent pas pour un arbre dépliable.

[Gtk.DirectoryList](https://docs.gtk.org/gtk4/class.DirectoryList.html) charge
déjà les entrées de façon asynchrone. À chaque lot, le gestionnaire de
items-changed reconstruisait le dictionnaire des URI et une deuxième liste
remote_entries sans aucun lecteur. Désormais seuls les éléments retirés et
ajoutés modifient l’index. Le moniteur GIO, le tri, le filtre, la présentation
spéciale de network:/// et les contrôles de génération restent en place.
La racine réseau reconstruit encore ses lignes de connexions.

### Actions comparées

Référence consultée pour les actions et raccourcis dans
[nautilus-files-view.c](https://gitlab.gnome.org/GNOME/nautilus/-/blob/main/src/nautilus-files-view.c).

| Fonction | Décision et preuve |
|---|---|
| Ctrl+A et sélection multiple | Conserver Gtk.MultiSelection sur les lignes triées et filtrées. |
| Ctrl+Maj+I | Remplacer la boucle par la [différence symétrique](https://docs.gtk.org/gtk4/method.Bitset.difference.html) puis [set_selection](https://docs.gtk.org/gtk4/method.SelectionModel.set_selection.html). Un seul changement de sélection pour 128 lignes attendu sur GVfs. |
| Ctrl+S | Ajouter le motif manquant via [GLib.PatternSpec](https://docs.gtk.org/glib/struct.PatternSpec.html) compilé une fois comme dans [nautilus_directory_match_pattern](https://gitlab.gnome.org/GNOME/nautilus/-/blob/main/src/nautilus-directory.c). Le test vérifie accents, casse, joker, ligne cachée, absence de résultat et abandon après navigation. |
| Archives locales | Le test GTK vérifie les cinq actions enregistrées du menu ZIP. Les tests du moteur couvrent création ZIP et tar.gz, lecture, extraction partielle, refus de liens et de chemins sortants, non-écrasement et annulation. Le menu distant n’expose pas ces actions. |
| Écarts d’archives | Nautilus utilise notamment ZIP chiffré, 7z et TAR/XZ. Mirivue lit déjà tar.xz mais ne crée que ZIP et tar.gz. Examiner [GNOME Autoar](https://gitlab.gnome.org/GNOME/gnome-autoar/-/blob/master/gnome-autoar/autoar-compressor.h) pour la création asynchrone. Avant migration, démontrer la conservation du contrôle des modifications de sources, du répertoire temporaire privé et de la publication sans écrasement. Risque élevé, complexité moyenne. |

Le test GTK vérifie le câblage du menu et appelle l’action de sélection avec
une réponse simulée. Il ne valide pas chaque dialogue d’archive de bout en bout.

### Protocole de mesure

Dans le workflow qualification-gio, le paquet installé sous Debian 13 ouvre
une fenêtre GTK réelle sous Xvfb. Après les coupures de transfert, le banc
debian/qualify-network.py mesure le chargement de 4 096 fichiers vides via
le même modèle Gtk.DirectoryList en local puis par montage GVfs sur boucle
locale limitée à 120 Mbit/s. Il contrôle le nombre et les noms des entrées,
puis inverse 128 lignes dans un sous-dossier. La durée s’arrête au chargement
du modèle trié, avant la fin éventuelle du rendu. Chaque mesure est une
observation sur un runner distinct. Le témoin local ne mesure pas le scanner
local usuel de Mirivue. Les temps ne constituent pas des seuils de réussite.

| Montage | Inventaire RC1 | Inventaire modifié | Inversion RC1 | Inversion modifiée |
|---|---:|---:|---:|---:|
| SMB | 2,673 s | 4,205 s | 83,888 ms | 2,881 ms |
| SFTP | 4,940 s | 3,663 s | 134,555 ms | 2,652 ms |

[Mesures du code RC1](https://github.com/denamiel/Mirivue-gnome/actions/runs/51479456812)
et [mesures après correction](https://github.com/denamiel/Mirivue-gnome/actions/runs/51479814596).
Les témoins locaux respectifs passent de 1,507 à 2,010 s et de 2,375 à
1,893 s. Chaque montage a livré 41 lots. Le nombre de notifications de
sélection passe de 128 à une sur les deux protocoles. Les variations des
temps d’inventaire ne démontrent pas un gain global. Pour suivre cette
variabilité, le banc répète désormais trois fois chaque inventaire et affiche
la somme des tailles successives de l’ancien index sur les lots observés.

## Fedora et retour à la stable

Le 24 décembre 2026, [la liste COPR publique de pdenams](https://copr.fedorainfracloud.org/api_3/project/list/?ownername=pdenams)
ne contient qu’un projet GNOME. [La recette mirivue-gnome](https://copr.fedorainfracloud.org/api_3/package/list/?ownername=pdenams&projectname=mirivue-gnome)
suit main avec reconstruction automatique pour Fedora 44 et 45 x86_64.
Aucune cible testing isolée identifiée. Ne pas envoyer de construction
de cette branche à ce projet.

Les RPM GitHub portent le même nom de paquet. Ils remplacent la version
installée. Sauvegarder le profil avant essai. Le retour à la stable change
le paquet sans restaurer les préférences. Les commandes ci-dessous vérifient
le condensat publié par l’API GitHub pour chaque fichier téléchargé.

```bash
mirivue_rpm_github() (
    set -eu
    fedora=$(rpm -E %fedora)
    case "$fedora" in 44|45) ;; *) exit 1 ;; esac
    case "$1" in
        1.0.7-rc.1|1.0.7-rc.2) action=install ;;
        1.0.6) action=downgrade ;;
        *) exit 1 ;;
    esac
    filename="mirivue-gnome-${1/-/.}-1.fc${fedora}.noarch.rpm"
    repo=denamiel/Mirivue-gnome
    cd "$(mktemp -d)"
    curl -fsSL "https://api.github.com/repos/$repo/releases/tags/v$1" -o release.json
    python3 - "$filename" <<'PY' > checksum
import json, sys
name = sys.argv[1]
asset, = [a for a in json.load(open('release.json'))['assets'] if a['name'] == name]
algorithm, digest = asset['digest'].split(':')
if algorithm != 'sha256':
    raise ValueError(algorithm)
print(digest, name)
PY
    curl -fsSL "https://github.com/$repo/releases/download/v$1/$filename" -o "$filename"
    sha256sum -c checksum
    sudo dnf "$action" "./$filename"
)
```

Après publication, lancer `mirivue_rpm_github 1.0.7-rc.2` pour tester.
Pour revenir à la stable depuis cette préversion, lancer `mirivue_rpm_github 1.0.6`.

## Modification externe pendant le chargement local

Un [essai Wayland sur Ubuntu 26.04](https://github.com/denamiel/Mirivue-gnome/actions/runs/51479814658/job/159089693952)
a expiré en attendant la nouvelle taille. En forçant une écriture entre les
deux lectures de basic_entry, on reproduit une ligne de 5 octets munie de
la signature du nouveau fichier de 23 octets. Elle pouvait passer le contrôle
du cache. Le journal seul ne permet pas de prouver que cette course précise a
provoqué le délai. Pour un fichier ordinaire, un unique lstat fournit désormais
taille et signature. Un lien reste identifié par sa propre signature et affiche
la taille de sa cible. Le test de régression vérifie aussi le refus de la ligne
périmée par le cache. Le délai du test Wayland reste inchangé.
