# Borne Visiteurs AEOS — Self-service + QR Code Nedap Invite

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0+-green?logo=flask)
![AEOS](https://img.shields.io/badge/Nedap_AEOS-SOAP-orange)
![QR Code](https://img.shields.io/badge/QR_Code-Nedap_Invite-purple)
![License](https://img.shields.io/badge/License-MIT-yellow)

**Borne d'accueil visiteurs en libre-service** intégrée aux web services AEOS de Nedap. Le visiteur s'enregistre, un QR code est généré et assigné dans AEOS, puis le visiteur scanne le QR au lecteur **Nedap Invite** pour accéder au bâtiment.

## Flux d'enregistrement

```
   VISITEUR                         BORNE                           AEOS
      │                               │                               │
      │  1. Saisit nom, email,        │                               │
      │     entreprise                 │                               │
      │  ─────────────────────────►    │                               │
      │                               │  2. findEmployee               │
      │  3. Sélectionne la            │  ──────────────────────────►   │
      │     personne de contact        │  ◄──────────────────────────   │
      │  ─────────────────────────►    │                               │
      │                               │  4. addVisitor (VisitorInfo)   │
      │                               │  ──────────────────────────►   │
      │                               │  ◄── CarrierId                 │
      │                               │                               │
      │                               │  5. addIdentifier              │
      │                               │     (QR BadgeNumber)           │
      │                               │  ──────────────────────────►   │
      │                               │                               │
      │                               │  6. addCarrierAuthorisation    │
      │                               │     (Template visiteur)        │
      │                               │  ──────────────────────────►   │
      │                               │                               │
      │  7. QR code affiché           │  8. Email au contact           │
      │  ◄─────────────────────────    │  ──────────── SMTP ──────►    │
      │                               │                               │
      │  9. Scanne QR au lecteur      │                               │
      │     Nedap Invite ─────────────┼───────── Accès accordé ──────► │
      │                               │                               │
```

## Opérations AEOS SOAP utilisées

| Opération WSDL | Données | Usage |
|-----------------|---------|-------|
| `addVisitor` | `VisitorInfo` (LastName, FirstName, Email, Company, ContactPersonId, ArrivalDateTime, LeaveDateTime) | Créer le visiteur |
| `addIdentifier` | `CarrierIdentifierData` (CarrierId, IdentifierType, BadgeNumber) | Assigner le QR code au visiteur |
| `addCarrierAuthorisation` | CarrierId + TemplateId | Attribuer le template d'autorisation |
| `findEmployee` | `EmployeeInfo` (LastName*) | Rechercher la personne de contact |
| `findVisitor` | `VisitorInfo` (Email) | Vérifier si le visiteur est déjà enregistré |
| `findTemplate` | `TemplateInfo` (Name*) | Découvrir les templates disponibles |
| `findIdentifierType` | `IdentifierTypeInfo` | Trouver l'ID du type QR/Invite |
| `blockIdentifier` | `IdentifierBlockData` (IdentifierType, BadgeNumber, Reason) | Bloquer le QR au départ |

## Modèle de données AEOS (WSDL)

### VisitorInfo (extends PersonInfo extends CarrierInfo)

```
CarrierInfo:
    Id, NetworkId, CarrierType, UnitId, ArrivalDateTime, LeaveDateTime

PersonInfo:
    LastName, PersonnelNo, FirstName, MiddleName, Email, PhoneNo, MobilePhoneNo

VisitorInfo:
    ContactPersonId, ContactPersonIds[], Company, GuideIds[], PersonToVisitId
```

### CarrierIdentifierData (pour addIdentifier)

| Champ | Type | Description |
|-------|------|-------------|
| `CarrierId` | long | ID du visiteur créé par addVisitor |
| `IdentifierType` | long | ID du type QR/Invite (config AEOS) |
| `BadgeNumber` | string | Code unique encodé dans le QR |

### IdentifierTypeInfo (pour findIdentifierType)

| Champ | Type | Description |
|-------|------|-------------|
| `Id` | long | ID du type |
| `Name` | string | "QR Code", "Invite", "MIFARE"… |
| `IdentificationType` | string | Type technique |
| `MinimumValue` | string | Valeur min du badge number |
| `MaximumValue` | string | Valeur max du badge number |

## Lecteur Nedap Invite

Le **Nedap Invite** est un lecteur QR code conçu pour l'accueil visiteurs :
- Lit les QR codes affichés sur smartphone ou papier
- Communiqué avec le serveur AEOS via le protocole standard
- Le `BadgeNumber` dans le QR correspond à l'`IdentifierType` configuré dans AEOS
- L'accès est accordé/refusé selon le template d'autorisation du visiteur

## Stack technique

| Composant | Technologie |
|-----------|------------|
| Backend | Python 3.10+, Flask 3 |
| AEOS SOAP | Zeep (addVisitor, addIdentifier, findEmployee…) |
| QR Code | qrcode + Pillow (génération image PNG) |
| Notifications | SMTP (email au contact) |
| Frontend | HTML/CSS/JS — interface tactile pour borne/tablette |

## Installation

```bash
git clone https://github.com/jmanu1983/visitor-kiosk.git
cd visitor-kiosk

python -m venv .venv
.venv\Scripts\activate

pip install -r requirements.txt
```

## Configuration

### 1. Identifier l'ID du type QR/Invite

Lancez l'application et ouvrez `/admin` pour lister les `IdentifierType` configurés dans AEOS. Notez l'`Id` du type QR Code / Invite.

### 2. Variables d'environnement

```bash
cp .env.example .env
```

```ini
# AEOS
AEOS_WSDL_URL=https://votre-serveur-aeos:8443/aeosws?wsdl
AEOS_WS_USER=votre_utilisateur
AEOS_WS_PASSWORD=votre_mot_de_passe
AEOS_QR_IDENTIFIER_TYPE_ID=10    # ID du type QR/Invite
AEOS_VISITOR_TEMPLATE=Visitor Standard

# Borne
KIOSK_SITE_NAME=Accueil Principal
DEFAULT_VISIT_HOURS=8

# Email (SMTP)
SMTP_HOST=smtp.votre-domaine.com
SMTP_USER=kiosk@votre-domaine.com
SMTP_PASSWORD=votre_mot_de_passe
```

## Utilisation

```bash
python app.py
```

| URL | Description |
|-----|-------------|
| http://localhost:5002 | Borne visiteurs (mode kiosk/tablette) |
| http://localhost:5002/admin | Administration (types, templates, health) |

### API REST

| Endpoint | Méthode | Description |
|----------|---------|-------------|
| `/api/contacts/search?q=Dup` | GET | Recherche personne de contact (findEmployee) |
| `/api/checkin` | POST | Enregistrement complet du visiteur |
| `/api/checkout` | POST | Départ — blocage du QR code |
| `/api/qrcode/{badge}` | GET | Image QR code PNG |
| `/api/templates` | GET | Templates AEOS (findTemplate) |
| `/api/identifier-types` | GET | Types d'identifiants (findIdentifierType) |
| `/api/health` | GET | Health check |

## Structure du projet

```
visitor-kiosk/
├── app.py                      # Serveur Flask + routes API
├── services/
│   ├── aeos_visitor.py         # Client AEOS SOAP (Zeep) — visiteurs + identifiants
│   └── notification.py         # Service email SMTP
├── templates/
│   ├── kiosk.html              # Interface borne (tactile)
│   └── admin.html              # Page admin (discovery AEOS)
├── static/
│   ├── kiosk.css               # Style sombre, tactile
│   └── kiosk.js                # Logique multi-étapes
├── .env.example
├── requirements.txt
└── README.md
```

## Licence

Ce projet est sous licence MIT.
