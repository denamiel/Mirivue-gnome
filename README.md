# Mirivue GNOME

Gestionnaire de fichiers et de médias à deux panneaux pour GNOME, écrit en
Python avec GTK4, libadwaita et GIO. Cette édition ne dépend pas de Qt, PySide,
KIO ou KDE.

## Version et état

**1.0.8** est le candidat de maintenance de la stable 1.0.7 : remplacement atomique sur un même volume sans recopie, et synchronisation de la destination avant suppression de l’original lors d’un déplacement entre volumes. La 1.0.7 reste distribuée jusqu’à qualification ; les fonctions testing ne sont pas incluses.
L’actualisation des dossiers par GIO reste automatique et F5 reste disponible.

La série bêta **1.0** conserve les fonctionnalités de 0.6.24. Les sauvegardes des métadonnées
conservent le premier original avec un suivi de provenance vérifié ; les anciennes
sauvegardes successives sont conservées.

Cette version reprend les améliorations de 0.6.24 et rapproche les opérations de fichiers des conventions de Nautilus :
renommage individuel par popover, transferts et annulation groupés, propriétés
récursives GIO, recherche récursive et modèles de documents. La restauration des
onglets et les préférences par dossier sont facultatives et propres à Mirivue.

GitHub Actions valide les paquets Fedora et Arch sous Xvfb. Le même paquet Debian est testé dans des sessions GNOME Wayland sur Debian 13, Ubuntu 24.04 et Ubuntu 26.04.
Voir [BETA-1.0.0.md](BETA-1.0.0.md) pour l’historique de cette qualification et
[NATIF-GNOME-0.6.24.md](NATIF-GNOME-0.6.24.md) pour la portée du rapprochement avec Nautilus.

## Licence

Mirivue GNOME est publié sous **GPL-3.0-or-later** : GNU GPL version 3 ou toute
version ultérieure. Voir [COPYING](COPYING) pour la déclaration du projet et
[LICENSE](LICENSE) pour le texte intégral. Les bibliothèques installées
séparément conservent leurs licences propres.

## Dépendances

- Python 3.11 ou plus récent ; PyGObject ; GTK 4.12+ ; libadwaita 1.5+.
- GIO/GVfs, GnomeDesktop 4 et Poppler GLib pour les emplacements et aperçus.
- Pillow, Mutagen, MediaInfo, FFmpeg/FFprobe et GStreamer pour les médias.
- ExifTool, MKVToolNix CLI et `pactl` sont utilisés si les fonctions associées
  sont disponibles. Les paquets proposent ces composants sans dépendance KDE.

Les noms précis des paquets diffèrent entre Fedora et Arch ; ils figurent dans
le fichier `.spec` et le modèle `PKGBUILD.in`. Les codecs disponibles dépendent
des paquets multimédias installés sur le système.

## Installation native

Les paquets installent `mirivue-gnome` dans `/usr/bin`, le module Python dans
les bibliothèques Python du système et l'icône dans le thème hicolor.
Le lanceur conserve l'identité `org.pdenams.Mirivue.Gtk4`.

Les chemins des réglages, du cache et des données personnelles restent ceux de
Mirivue GTK4 (`mirivue-gtk4` dans les répertoires XDG). Les deux éditions GNOME et
KDE gardent leurs propres fichiers. Aucune association de fichiers par défaut
ni service `org.freedesktop.FileManager1` n'est installé ou modifié.

Si Mirivue a été installé avec l'ancien `.run`, un lanceur dans votre compte peut
masquer le nouveau lanceur système. Le script suivant détecte le lanceur géré :

```bash
/usr/bin/python3 /usr/share/mirivue-gnome/transition_user_install.py
```

Après installation du paquet, avec votre compte habituel et sans `sudo` :

```bash
/usr/bin/python3 /usr/share/mirivue-gnome/transition_user_install.py --apply
```

Il déplace uniquement le lanceur reconnu dans une sauvegarde datée, conserve
l'ancien programme et ne modifie aucun réglage. Un lanceur personnalisé est
refusé et conservé. L'ancien `.run` ne doit plus servir à mettre à jour
l'installation gérée par DNF ou pacman.

## Installation et mises à jour selon le système

### CachyOS / Arch Linux x86_64

Le [dépôt Pacman signé Mirivue](https://github.com/denamiel/mirivue-arch) distribue
les paquets GNOME et KDE séparément. Suivre une seule fois son
[guide d'installation](https://github.com/denamiel/mirivue-arch#installation-sur-arch--cachyos-x86_64)
pour vérifier la clé publique et ajouter le dépôt, puis :

```bash
sudo pacman -Syu mirivue-gnome
```

Les mises à jour suivantes passent par `sudo pacman -Syu`. Aucune clé privée
ni connexion GitHub n'est nécessaire sur l'ordinateur client. L'édition GNOME
n'installe pas les dépendances KDE de l'autre édition.

### Debian 13 et Ubuntu 24.04 / 26.04

Télécharger le paquet `mirivue-gnome_*_all.deb` depuis les [Releases GitHub](https://github.com/denamiel/Mirivue-gnome/releases), puis l’installer avec `sudo apt install ./mirivue-gnome_*_all.deb` depuis son dossier de téléchargement.

### Fedora

Les RPM stables sont disponibles dans le [dépôt COPR commun pdenams/applications](https://copr.fedorainfracloud.org/coprs/pdenams/applications/) pour Fedora 44 et 45 x86_64.

Pour une première installation :

```bash
sudo dnf copr enable pdenams/applications
sudo dnf install mirivue-gnome
```

Si Mirivue est déjà installé, suivez le [guide de migration Fedora / COPR](https://github.com/denamiel/Mirivue/blob/main/FEDORA.md). Le dépôt historique reste disponible pendant la transition ; les dépôts testing individuels restent distincts.

Pour les mises à jour :

```bash
sudo dnf upgrade --refresh mirivue-gnome
```

Les environnements réellement distribués dépendent des constructions COPR réussies. Une réussite GitHub Actions ne prouve pas à elle seule une publication COPR.

Les archives Actions et les installations manuelles restent distinctes du suivi
par dépôt. L'AUR n'est pas utilisé par le dépôt Pacman Mirivue.

## Tests automatiques

```bash
xvfb-run -a dbus-run-session -- bash packaging/verify.sh
```

Ce contrôle nécessite les dépendances natives GTK installées. Il utilise des
répertoires XDG temporaires et ouvre une vraie fenêtre GTK sous Xvfb, sans
utiliser les réglages ou les fichiers personnels. Il ne compare pas visuellement
Mirivue et Nautilus et ne prouve pas leur identité d'apparence.

GitHub Actions vérifie Ubuntu 24.04, Fedora 44, Fedora 45 et Arch ; les paquets
Fedora et Arch sont installés et leur lanceur est ensuite testé hors des sources.

## Publication

Voir [packaging/PUBLICATION.md](packaging/PUBLICATION.md). Les sources sont déjà
hébergées sur GitHub et le dépôt Pacman signé est publié. Celui-ci suit les
commits `main` ayant réussi le workflow requis. COPR reste un circuit Fedora
distinct dont les réglages SCM et webhooks sont externes au code.
Aucune publication dans l'AUR n'est effectuée automatiquement.

## Documentation installée

Les paquets contenant la révision documentaire installent les guides dans
`/usr/share/doc/mirivue-gnome/`, en conservant leurs sous-dossiers.
Le contenu copié est comparé aux sources pendant le conditionnement.
Sur Fedora, cette livraison porte la révision RPM `2` pour `1.0.0~beta.2` ;
les versions applicatives restent inchangées. Une mise à jour du dépôt GitHub
seul ne remplace pas les documents d'un paquet déjà installé.
