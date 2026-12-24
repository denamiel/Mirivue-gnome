# Audit GNOME avant 1.0.7-rc.1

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
