"""
AEOS Visitor Kiosk — Self-service check-in with QR code for Nedap Invite reader

A touch-screen kiosk application that allows visitors to self-register:
1. Visitor enters name, email, company
2. Visitor selects or searches their contact person (AEOS findEmployee)
3. System creates the visitor in AEOS (SOAP addVisitor)
4. System assigns a QR code identifier (SOAP addIdentifier with Invite type)
5. System assigns an authorisation template (SOAP addCarrierAuthorisation)
6. QR code is displayed on screen → visitor scans at Nedap Invite reader
7. Contact person is notified by email

AEOS SOAP operations used:
    addVisitor          → Create VisitorInfo (LastName, FirstName, Email,
                          Company, ContactPersonId, ArrivalDateTime, LeaveDateTime)
    addIdentifier       → CarrierIdentifierData (CarrierId, IdentifierType, BadgeNumber)
    addCarrierAuthorisation → Assign template to carrier
    findEmployee        → Search contact persons by name
    findVisitor         → Check if visitor already exists
    findTemplate        → List available authorisation templates
    findIdentifierType  → Discover QR code / Invite identifier type
    blockIdentifier     → Block QR code when visit ends
    findEntrance        → List entrances for display
"""

import io
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

import qrcode
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file

from services.aeos_visitor import AeosVisitorService
from services.notification import NotificationService

load_dotenv()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
DEFAULT_VISIT_HOURS = int(os.getenv("DEFAULT_VISIT_HOURS", "8"))
KIOSK_SITE_NAME = os.getenv("KIOSK_SITE_NAME", "Accueil Principal")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("visitor-kiosk")

# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)
app.config["SECRET_KEY"] = SECRET_KEY

aeos = AeosVisitorService()
notifier = NotificationService()


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Render the kiosk welcome screen."""
    return render_template("kiosk.html", site_name=KIOSK_SITE_NAME)


@app.route("/admin")
def admin():
    """Render the admin dashboard."""
    return render_template("admin.html", site_name=KIOSK_SITE_NAME)


# ---------------------------------------------------------------------------
# API — Contact person search
# ---------------------------------------------------------------------------

@app.route("/api/contacts/search")
def api_search_contacts():
    """
    Search AEOS employees as potential contact persons.

    Uses SOAP findEmployee to search by name.
    Returns: Id, LastName, FirstName, Email, DepartmentId
    """
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"contacts": [], "message": "Saisissez au moins 2 caractères"})

    try:
        contacts = aeos.search_employees(query)
        return jsonify({"contacts": contacts})
    except Exception as exc:
        logger.error("Contact search failed: %s", exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# API — Visitor check-in (main flow)
# ---------------------------------------------------------------------------

@app.route("/api/checkin", methods=["POST"])
def api_checkin():
    """
    Full visitor check-in flow:

    1. Validate input
    2. findVisitor → check if already registered today
    3. addVisitor → create visitor in AEOS
    4. addIdentifier → assign QR code (Nedap Invite)
    5. addCarrierAuthorisation → assign visitor template
    6. Generate QR code image
    7. Send notification to contact person
    8. Return QR code URL + visit details

    Request body:
        {
            "first_name": "Marie",
            "last_name": "Dupont",
            "email": "marie@example.com",
            "company": "Acme SA",
            "contact_person_id": 12345,
            "visit_reason": "Réunion technique",
            "visit_hours": 4
        }
    """
    data = request.get_json()
    if not data:
        return jsonify({"error": "Corps de requête manquant"}), 400

    # Validate required fields
    required = ["first_name", "last_name", "email", "contact_person_id"]
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({"error": f"Champs requis manquants: {', '.join(missing)}"}), 400

    first_name = data["first_name"].strip()
    last_name = data["last_name"].strip()
    email = data["email"].strip()
    company = data.get("company", "").strip()
    contact_person_id = int(data["contact_person_id"])
    visit_reason = data.get("visit_reason", "")
    visit_hours = int(data.get("visit_hours", DEFAULT_VISIT_HOURS))

    now = datetime.now(timezone.utc)
    arrival = now
    leave = now + timedelta(hours=visit_hours)

    try:
        # Step 1: Check if visitor already registered today
        existing = aeos.find_existing_visitor(email, arrival)
        if existing:
            logger.info("Visitor %s already registered (CarrierId=%d)", email, existing["carrier_id"])
            return jsonify({
                "status": "already_registered",
                "message": f"Vous êtes déjà enregistré(e) pour aujourd'hui.",
                "carrier_id": existing["carrier_id"],
                "badge_number": existing.get("badge_number", ""),
                "qr_url": f"/api/qrcode/{existing.get('badge_number', '')}",
            })

        # Step 2: Create visitor in AEOS (SOAP addVisitor)
        carrier_id = aeos.create_visitor(
            last_name=last_name,
            first_name=first_name,
            email=email,
            company=company,
            contact_person_id=contact_person_id,
            arrival=arrival,
            leave=leave,
        )
        if not carrier_id:
            return jsonify({"error": "Échec de la création du visiteur dans AEOS"}), 502

        logger.info("AEOS addVisitor OK: %s %s → CarrierId=%d", first_name, last_name, carrier_id)

        # Step 3: Generate QR code badge number and assign identifier
        badge_number = aeos.assign_qr_identifier(carrier_id)
        if not badge_number:
            return jsonify({"error": "Échec de l'attribution du QR code AEOS"}), 502

        logger.info("AEOS addIdentifier OK: CarrierId=%d → BadgeNumber=%s", carrier_id, badge_number)

        # Step 4: Assign authorisation template
        template_ok = aeos.assign_visitor_template(carrier_id)
        if template_ok:
            logger.info("AEOS addCarrierAuthorisation OK: CarrierId=%d", carrier_id)

        # Step 5: Send notification to contact person
        contact = aeos.get_employee_by_id(contact_person_id)
        if contact and contact.get("Email"):
            notifier.send_visitor_arrival(
                contact_email=contact["Email"],
                contact_name=contact.get("FirstName", ""),
                visitor_name=f"{first_name} {last_name}",
                visitor_company=company,
                visit_reason=visit_reason,
                arrival_time=arrival,
            )

        return jsonify({
            "status": "success",
            "message": f"Bienvenue {first_name} ! Présentez le QR code au lecteur Invite.",
            "carrier_id": carrier_id,
            "badge_number": badge_number,
            "qr_url": f"/api/qrcode/{badge_number}",
            "valid_until": leave.isoformat(),
            "contact_person": contact.get("FirstName", "") + " " + contact.get("LastName", "") if contact else "",
        })

    except Exception as exc:
        logger.error("Check-in failed for %s %s: %s", first_name, last_name, exc)
        return jsonify({"error": f"Erreur lors de l'enregistrement: {exc}"}), 500


# ---------------------------------------------------------------------------
# API — QR Code generation
# ---------------------------------------------------------------------------

@app.route("/api/qrcode/<badge_number>")
def api_qrcode(badge_number: str):
    """
    Generate a QR code image for the given badge number.

    The QR code content matches what the Nedap Invite reader expects:
    the raw badge number string that maps to an AEOS IdentifierType.
    """
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=12,
        border=4,
    )
    qr.add_data(badge_number)
    qr.make(fit=True)

    img = qr.make_image(fill_color="#1a1d27", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)

    return send_file(buffer, mimetype="image/png", download_name=f"visitor-{badge_number}.png")


# ---------------------------------------------------------------------------
# API — Visitor checkout
# ---------------------------------------------------------------------------

@app.route("/api/checkout", methods=["POST"])
def api_checkout():
    """
    Check out a visitor: block their QR identifier in AEOS.

    Uses SOAP blockIdentifier to invalidate the QR code immediately.
    """
    data = request.get_json()
    badge_number = data.get("badge_number", "").strip() if data else ""
    if not badge_number:
        return jsonify({"error": "badge_number requis"}), 400

    try:
        success = aeos.block_identifier(badge_number)
        if success:
            return jsonify({"status": "checked_out", "message": "Au revoir ! QR code désactivé."})
        return jsonify({"error": "Impossible de bloquer l'identifiant"}), 502
    except Exception as exc:
        logger.error("Checkout failed for %s: %s", badge_number, exc)
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# API — Admin endpoints
# ---------------------------------------------------------------------------

@app.route("/api/templates")
def api_templates():
    """List AEOS authorisation templates (SOAP findTemplate)."""
    try:
        templates = aeos.list_templates()
        return jsonify({"templates": templates})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/identifier-types")
def api_identifier_types():
    """List AEOS identifier types (SOAP findIdentifierType)."""
    try:
        types = aeos.list_identifier_types()
        return jsonify({"identifier_types": types})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/health")
def api_health():
    """Health check."""
    aeos_ok = aeos.test_connection()
    return jsonify({
        "status": "ok" if aeos_ok else "degraded",
        "aeos_soap": "connected" if aeos_ok else "error",
        "site": KIOSK_SITE_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "5002")),
        debug=os.getenv("FLASK_DEBUG", "false").lower() == "true",
    )
