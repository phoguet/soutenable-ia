# Poser les questions, avec ou sans code

Sommaire : [forme](#forme-dun-message), [avec du code](#avec-du-code), [sans code](#sans-code),
[du langage courant aux champs](#du-langage-courant-aux-champs), [message au prestataire](#message-au-prestataire).

## Forme d'un message

Chaque message contient, dans cet ordre, et se termine là :

1. une phrase sur ce qui vient d'être appris, si elle aide ;
2. **une seule question**, en langage courant, à laquelle on répond en quelques mots ;
3. ce que la réponse change ;
4. la valeur qui sera retenue sans réponse.

> J'ai lu le journal : il couvre neuf jours, trop peu pour connaître votre année.
>
> **Combien de comptes rendus pensez-vous produire par mois ?**
>
> Ce nombre fixe presque tout le total. Si vous ne savez pas, je compterai entre 10 et 40.

La question suivante part après la réponse, et en tient compte : une réponse peut en rendre une autre inutile. « Je ne sais pas » est
une réponse : retenir la fourchette annoncée, qualité `estimee`, et passer à la suite. Une réponse chiffrée devient une hypothèse,
qualité `estimee`, source « réponse de l'utilisateur » et date du jour ; `mesuree` si elle vient d'un relevé ou d'une facture.

## Avec du code

Trois questions au plus. Prendre celles dont la réponse déplace le plus le total ou le premier conseil, dans cet ordre :

1. la fréquence ou le volume annuel, quand le journal est absent ou couvre moins de quatre semaines ;
2. la fréquence du geste que vise le premier levier pressenti : un conseil d'espacer une tâche suppose de savoir combien de fois
   elle tourne ;
3. l'utilité : qui se sert du résultat, et ce qui se passerait sans lui.

Une fonction dont seule la fréquence manque ne s'écarte pas du périmètre sans avoir posé la question. La joindre à celle qui porte
sur sa voisine : « Combien de veilles complètes par mois, et combien de rapides ? » compte pour une seule question.

## Sans code

La description de l'utilisateur remplace l'inventaire. Sept questions au plus, en sautant celles dont la réponse est déjà connue :

| Ordre | Ce qu'on cherche | Question type |
|---|---|---|
| 1 | L'utilité | À quoi sert-il surtout, et que feraient les gens sans lui ? |
| 2 | Le volume | Combien de demandes reçoit-il par mois ? À défaut : combien de personnes s'en servent, et à quel rythme ? |
| 3 | Un relevé | Pouvez-vous obtenir une facture ou un export de consommation ? S'il arrive, il remplace les questions 4 à 6 |
| 4 | Le modèle | Savez-vous quel modèle ou quel service d'IA il utilise ? |
| 5 | La longueur des réponses | Une réponse fait-elle plutôt une phrase, un paragraphe ou une page ? |
| 6 | Ce qu'il lit, et les étapes | Cherche-t-il dans des documents, ou enchaîne-t-il plusieurs étapes avant de répondre ? |
| 7 | L'hébergement | Tourne-t-il chez un fournisseur en ligne, ou sur une machine à vous ou louée pour vous ? |

Un projet pas encore construit se traite de la même façon, avec les volumes prévus. L'étude compare alors des choix de conception :
`S0` décrit le projet tel qu'il est envisagé, et le rapport le dit.

Ces questions ne remplacent pas la validation : le tableau d'`entrees.py` vient après la dernière, avec toutes les données.

La réponse finale annonce que l'étude repose sur une description, sans code ni relevé, et donne le message au prestataire quand
un prestataire ou un service informatique détient les réponses.

## Du langage courant aux champs

Repères du skill, non mesurés, à inscrire avec la qualité `defaut` :

| Réponse | Champ |
|---|---|
| Une phrase, un paragraphe, une page | `jetons_sortie` : 20 à 60, 80 à 250, 500 à 900. Si le modèle raisonne, ajouter une plage pour ce brouillon invisible, dite « posée », et donner aussi le total sans lui |
| « Il cherche dans nos documents » | `jetons_entree` : 2 000 à 10 000 par appel, et un appel de recherche ou de reformulation à prévoir |
| « Il enchaîne des étapes » | `appels_par_unite` : 3 à 10 |
| Modèle inconnu, fournisseur connu | Deux copies du scénario, un petit et un grand modèle de ce fournisseur ; donner les deux totaux |
| Nom de modèle donné, mais introuvable | Demander le nom exact, tel qu'il figure sur la facture ou dans la configuration. Sans réponse, traiter comme un modèle inconnu et le dire dès la première phrase |
| Modèle et fournisseur inconnus | Même méthode avec un petit et un grand modèle courants, nommés comme des suppositions |

Le petit et le grand se choisissent parmi les modèles courants du fournisseur, d'après la page qui les présente, sans ses versions les plus lourdes (« pro »). Si la
question porte sur l'hébergement, calculer aussi la plus lourde, sans rapport : elle peut inverser le verdict.

Un seul rapport est remis : celui du modèle le plus plausible, à défaut le grand. Les totaux et les verdicts des autres copies vont
dans ses `commentaires.reserves`. Le modèle reste alors la première donnée à obtenir : le dire avant les gains.

## Message au prestataire

À adapter, et à remettre avec l'étude, jamais à la place des questions :

> Nous estimons l'empreinte environnementale de l'assistant. Pourriez-vous nous indiquer :
> 1. le ou les modèles utilisés (nom et version) et leur fournisseur ;
> 2. où ils tournent : chez ce fournisseur ou sur un serveur réservé, et dans quel pays ;
> 3. la consommation des derniers mois par modèle : requêtes, jetons lus, relus en cache et écrits, raisonnement compris, sans le
>    texte des échanges ;
> 4. le nombre d'appels au modèle pour une demande, étapes invisibles comprises ;
> 5. pour un serveur réservé : la machine, ses heures d'allumage, sa puissance en calcul et au repos.
