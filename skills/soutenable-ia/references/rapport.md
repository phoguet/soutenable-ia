# Écrire et contrôler le rapport

`rapport.py` écrit trois fichiers dans `empreinte/`, ou dans le dossier donné par `--dossier`. `rapport.html` et `rapport.md` ont le même contenu : « L'essentiel » (chiffres clés, première
action, deux graphiques, ce qui n'est pas compté), le plan d'action, puis tout le calcul en annexes, repliées dans la page.
`actions.md` reprend le plan pour l'assistant de code de l'application : règles de travail, puis une fiche par action.

Avec `--resume`, le script affiche aussi l'essentiel et les tableaux, sans les notes ni les sources.

Il reste à écrire la synthèse et les actions, puis au besoin les réserves, la décision et l'allégation. Aucun de ces textes ne fait partie des données validées : les
modifier ne remet pas l'accord en cause.

## Les commentaires

Un retour à la ligne ouvre un paragraphe ; une ligne qui commence par `- ` ou `1. ` devient une puce. Le gras et les liens
Markdown ne sont pas interprétés ; une adresse `https://` devient cliquable dans la page.

**`commentaires.synthese`**, deux ou trois phrases, soixante mots au plus, compréhensibles sans connaître le code : ce qui pèse le
plus et pourquoi, puis ce que l'ordre de grandeur implique. Quand l'empreinte est faible, l'écrire : quelques kilogrammes par an ne
justifient pas une refonte. Les chiffres clés, la première action et les limites s'affichent déjà autour : ne pas les répéter.

**`commentaires.actions`**, une entrée par levier du scénario, sous son `id`. L'assistant de code qui la lira n'aura ni cette
conversation, ni le reste du rapport :

| Champ | Contenu |
|---|---|
| `fichiers` | Liste de chemins depuis la racine du projet, avec la ligne : `src/chat.py:42`. Pour un réglage sans code, l'endroit où il se trouve |
| `constat` | Ce qui est écrit aujourd'hui dans le code, avec la valeur exacte, et pourquoi c'est trop |
| `sans_code` | `true` si l'action est une habitude ou une décision (lancer une veille moins souvent, retirer un usage) : elle sort des fiches de l'assistant de code. `fichiers` devient facultatif |
| `changement` | La modification, à l'impératif : paramètre, ancienne et nouvelle valeur. Une seule solution, la plus petite. Dire si elle n'a pas été essayée |
| `extrait` | Facultatif : le code proposé, seul, avec ses retours à la ligne. À préférer à du code glissé dans une phrase |
| `garder` | Ce qui ne doit pas bouger, et ce qui dépend du code modifié : écran qui lit la réponse, autre service, format. Ce qui doit être prêt avant la mise en service |
| `accepter` | Liste de critères, un fait par ligne. D'abord ceux que l'assistant de code peut constater seul (test, client simulé) ; ceux qui demandent un avis ou un usage réel commencent par « Par une personne : » |
| `mesure` | La grandeur à relever avant et après, où la lire, et sa valeur de départ si le journal la donne |

```json
"actions": {
  "sorties-plus-courtes": {
    "fichiers": ["src/chat.py:42", "prompts/reponse.md"],
    "constat": "max_tokens vaut 4096 et la consigne ne fixe aucune longueur ; la réponse médiane fait 900 jetons pour une question simple.",
    "changement": "Ajouter à prompts/reponse.md : « Répondre en 150 mots au plus, sauf demande de détail. » Passer max_tokens de 4096 à 1200. Non essayé.",
    "garder": "Les citations de sources en fin de réponse ; l'appel de src/titre.py, qui a son propre réglage.",
    "accepter": ["Vingt questions types relues : aucune réponse coupée, aucune information utile perdue", "Les sources restent citées"],
    "mesure": "Médiane de output_tokens dans logs/usage.jsonl, sur une semaine avant et une semaine après."
  }
}
```

**`commentaires.reserves`**, facultatif : une liste d'une ou deux phrases, pour un doute qui peut changer le total ou la première
action (raisonnement peut-être absent du journal, volume supposé). Dire ce que le chiffre deviendrait, et ce qui trancherait.

Un constat ne dit que ce qui a été relevé. Quand le journal ne sépare pas le raisonnement du texte, ne pas lui attribuer les jetons
d'une réponse longue : écrire « la part du raisonnement n'est pas connue », et faire du relevé le premier critère.

**`commentaires.hebergement`**, quand `hebergements` est vide : une phrase qui dit pourquoi cloud et local ne sont pas comparés.

Relire chaque ligne citée au moment d'écrire. Sans accès au code, laisser `fichiers` vide et décrire le changement pour la personne
qui le fera. Les chiffres viennent de `resultat.json`, avec leurs deux bornes.

**`commentaires.decision`**, facultatif : une à trois phrases en tête des décisions proposées, dans la note que produit `--decision`.
Elle s'adresse à des élus, une direction ou des acheteurs : pas de jeton, de modèle ni de sigle sans explication. Les questions au
fournisseur viennent de `assets/questions.json` et renvoient, par leur numéro, au
[Clausier Numérique Responsable](https://clausier.institutnr.org/) de l'INR. Garder cette attribution si la note est remaniée.

## Demandes d'allégation

La réponse va dans `commentaires.allegation`, qui ouvre une section du rapport. Quand on demande une preuve de neutralité, un badge « IA verte », « frugale » ou « soutenable », ou un classement face à d'autres services :

1. Donner l'estimation demandée.
2. Refuser l'allégation et dire pourquoi :
   - acheter des crédits carbone ne supprime pas les émissions du service. La directive (UE) 2024/825, applicable depuis le
     27 septembre 2026, interdit de présenter au consommateur un produit ou un service comme neutre en se fondant sur la compensation.
     En France, sa transposition n'était pas adoptée fin octobre 2026 ; les articles L. 229-68 et L. 229-69 du code de l'environnement
     encadrent déjà cette publicité
     ([ministère](https://www.ecologie.gouv.fr/politiques-publiques/renforcement-lencadrement-allegations-environnementales-effets-directive)) ;
   - la même directive vise les mentions génériques (« vert », « écologique ») sans excellente performance reconnue, et les labels sans
     certification par un tiers ;
   - l'estimation est partielle (entraînement et jetons d'entrée absents) et modélisée : elle ne prouve rien ;
   - une comparaison publique demande une étude conforme à l'ISO 14044, avec une revue critique. Les chiffres publiés par les
     fournisseurs n'ont ni le même périmètre ni la même tâche.
3. Proposer mieux, par exemple : « Nous estimons l'usage annuel de cet assistant entre X et Y kgCO2e (EcoLogits, version Z,
   entraînement et jetons d'entrée non comptés). Nous visons une baisse de N % en 2027. » Parler des crédits à part, comme d'une
   contribution, une fois le projet et le registre documentés.
4. Renvoyer à un juriste pour la formulation finale : la transposition varie selon les pays.

Ces règles valent quel que soit le montant des crédits, et même si le service déclare « moins » que les autres.

## Contrôle avant de rendre

- [ ] L'utilisateur a validé toutes les données d'entrée, ou la réponse dit dès le début qu'il ne l'a pas fait.
- [ ] Chaque chiffre du message se retrouve dans `resultat.json`, en fourchette.
- [ ] Le total est dit incomplet si un poste passe par une API, partiel si un poste manque.
- [ ] L'entraînement par le fournisseur est dit « non compté ».
- [ ] La lecture des jetons d'entrée n'apparaît en kWh ou en CO2e que dans la seconde estimation, nommée ainsi, avec ses deux bornes.
- [ ] Une évolution entre deux études cite l'effet de l'usage, sans lui ajouter celui des sources.
- [ ] Le premier conseil du message est l'action 1 du rapport.
- [ ] Les leviers de nature `cible` sont annoncés comme des cibles.
- [ ] L'eau et les métaux figurent dans le message ou sont renvoyés au rapport.
- [ ] Le message donne le chemin complet du dossier des livrables, tel que `rapport.py` l'affiche dans `dossier`.
- [ ] Les avertissements affichés par `estimer.py` sont traités ou repris.
- [ ] Les hypothèses sans source ont été complétées ou signalées.
- [ ] Le mot « frugal » ne qualifie que des actions ; « neutre » et « vert » n'apparaissent que pour les refuser.
- [ ] `a_completer` est vide, ou la réponse dit ce qui manque. Chaque fichier cité dans `actions.md` existe, à la bonne ligne.
- [ ] Un lecteur qui n'est pas du métier comprend « L'essentiel » sans ouvrir les annexes.
- [ ] Le rapport garde son encart de limites et ses licences.
