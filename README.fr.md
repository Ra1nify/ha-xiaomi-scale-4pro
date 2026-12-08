# Xiaomi Body Composition Scale 4 Pro

Intégration personnalisée Home Assistant pour la balance Xiaomi Body Composition Scale 4 Pro (`xiaomi.scales.s401` / `MJTZC05YM`).

[English (en-US)](README.md) | [Chinese (Simplified)](README.zh-Hans.md) | [Chinese (Traditional)](README.zh-Hant.md) | [French](README.fr.md) | [Japanese](README.ja.md) | [Korean](README.ko.md)

## Matériel

- Modèle : `MJTZC05YM` (`xiaomi.scales.s401`)
- ID produit BLE : `0x8C98` (`35992`)

## Fonctionnalités

- **BLE passif (`0xFE95`)** : Déchiffre les trames MiBeacon v5 (`0x6E16`) pour le poids, la fréquence cardiaque et la double impédance (`50 kHz` / `250 kHz`). Calcule la composition corporelle localement par BIA sans GATT.
- **BLE GATT actif (`0010`/`0019`, `001A`/`001B`)** : Fournit le poids en direct à `0.01 kg`, la composition corporelle sur 32 champs calculée par la balance, la synchronisation hors ligne non destructive et le nettoyage par palier (`>= 160` entrées : supprime les 8 plus anciennes entrées invité, puis enregistrées).
- **Membres (`ConfigSubentry`)** : Mode invité par défaut. Prend en charge jusqu'à 16 profils membres avec routage à 3 niveaux (`profile_id` -> distance poids/impédance -> invité).
- **Machine à états** : Séquence stricte `stage1_weight` -> `stage2_body_fat` -> `stage3_heart_rate` -> `completed`.
- **Tendances & journal** : Variations, moyenne 7 jours, variation 30 jours, direction, horodatage (`last_weigh_in`), résumé textuel et journal global (`sensor.weigh_in_log`).
- **Contrôles matériels** : Unité (`kg` / `jin` / `lb` ; le firmware CN mappe `lb` sur `kg`), mode de fonctionnement, mesure cardiaque, reconnexion rapide, GATT actif et libération Bluetooth de 5 minutes.
- **Synchronisation Xiaomi Cloud (optionnelle)** : Connexion QR, lecture des emplacements cloud, liaison 1-à-1, validation en direct et synchronisation fusion/écrasement (`HAOS <= 16` / `Mi Home <= 6`).

## Installation

### Méthode 1 : Lien GitHub (Marketplace HAOS / HACS)

1. Ouvrir **Paramètres -> Appareils et services -> Ajouter une intégration** (ou **HACS -> Dépôts personnalisés**).
2. Choisir **Ajouter depuis un lien GitHub** et saisir `https://github.com/Ra1nify/ha-xiaomi-scale-4pro` (Catégorie : `Integration`).
3. Télécharger et redémarrer Home Assistant.
4. Ajouter **Xiaomi Body Composition Scale 4 Pro** dans **Paramètres -> Appareils et services**.

### Méthode 2 : Manuelle

1. Copier `custom_components/xiaomi_scale_4pro` dans `config/custom_components/`.
2. Redémarrer Home Assistant et ajouter l'intégration.

## Configuration

- **Adresse MAC** : MAC Bluetooth de la balance (`AA:BB:CC:DD:EE:FF`).
- **BLE Bindkey** : Clé hexadécimale 32 caractères pour le déchiffrement passif.
- **BLE Token** (optionnel) : Jeton hexadécimal 24 caractères pour GATT actif.
- **Membres** : Ajouter, modifier ou supprimer les sous-entrées membres depuis la carte d'intégration.
- **Synchro Cloud** (optionnelle) : Autoriser par QR dans **Configurer -> Authentification QR cloud**.

## Identifiants BLE

- **Recommandé** : Extraire `beaconkey` (BLE Bindkey) et `token` (BLE Token) via [Xiaomi-cloud-tokens-extractor](https://github.com/AlexxIT/Xiaomi-cloud-tokens-extractor).
- **Android rooté** : Lire les entrées de l'appareil dans `/data/data/com.xiaomi.smarthome/databases/miio.db`.

## Services, événements et protocole

- `xiaomi_scale_4pro.assign_record` : Réassigner une entrée du journal à un membre ou `guest`.
- `xiaomi_scale_4pro.get_history` : Interroger l'état actuel, les tendances et l'historique d'un membre.
- `xiaomi_scale_4pro.cloud_sync` : Exécuter la synchronisation cloud (`both` / `mi_to_ha` / `ha_to_mi`, `merge` / `overwrite`).
- Événements : `xiaomi_scale_4pro_weigh_in`, `xiaomi_scale_4pro_small_object`, `xiaomi_scale_4pro_pet_weight`, `xiaomi_scale_4pro_baby_weight`, `xiaomi_scale_4pro_balance_result`.
- [Spécification du protocole (en-US)](PROTOCOL.md)
