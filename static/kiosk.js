/**
 * Visitor Kiosk — Client-side logic
 *
 * Multi-step check-in flow:
 * 1. Welcome → 2. Visitor form → 3. Contact search → 4. QR code display
 */

// ---------------------------------------------------------------------------
// Step navigation
// ---------------------------------------------------------------------------

function goToStep(stepId) {
    document.querySelectorAll(".step").forEach((s) => s.classList.remove("active"));
    document.getElementById(stepId).classList.add("active");
}

function resetKiosk() {
    // Clear all form fields
    document.getElementById("first_name").value = "";
    document.getElementById("last_name").value = "";
    document.getElementById("email").value = "";
    document.getElementById("company").value = "";
    document.getElementById("visit_reason").value = "";
    document.getElementById("visit_hours").value = "8";
    document.getElementById("contact-search").value = "";
    document.getElementById("contact_person_id").value = "";
    document.getElementById("contact-results").innerHTML = "";
    document.getElementById("selected-contact").style.display = "none";
    document.getElementById("btn-checkin").disabled = true;
    document.getElementById("checkout-badge").value = "";
    document.getElementById("checkout-message").innerHTML = "";
    goToStep("step-welcome");
}

// ---------------------------------------------------------------------------
// Contact person search (AEOS findEmployee)
// ---------------------------------------------------------------------------

let searchTimeout = null;

function searchContacts() {
    const query = document.getElementById("contact-search").value.trim();
    if (query.length < 2) {
        document.getElementById("contact-results").innerHTML = "";
        return;
    }

    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(async () => {
        try {
            const res = await fetch(`/api/contacts/search?q=${encodeURIComponent(query)}`);
            const data = await res.json();
            renderContacts(data.contacts || []);
        } catch (e) {
            console.warn("Contact search failed:", e);
        }
    }, 300);
}

function renderContacts(contacts) {
    const container = document.getElementById("contact-results");
    if (!contacts.length) {
        container.innerHTML = '<p style="color:var(--muted);text-align:center;padding:16px;">Aucun résultat</p>';
        return;
    }

    container.innerHTML = contacts
        .map((c) => {
            const initials = (c.FirstName?.[0] || "") + (c.LastName?.[0] || "");
            return `
                <div class="contact-item" onclick="selectContact(${c.Id}, '${esc(c.FirstName)} ${esc(c.LastName)}', '${esc(c.Email)}')">
                    <div class="avatar">${initials.toUpperCase()}</div>
                    <div class="info">
                        <div class="name">${esc(c.FirstName)} ${esc(c.LastName)}</div>
                        <div class="email">${esc(c.Email || "—")}</div>
                    </div>
                </div>
            `;
        })
        .join("");
}

function selectContact(id, name, email) {
    document.getElementById("contact_person_id").value = id;
    document.getElementById("contact-results").innerHTML = "";
    document.getElementById("contact-search").value = "";

    const selected = document.getElementById("selected-contact");
    selected.innerHTML = `Personne de contact : <strong>${name}</strong> (${email})`;
    selected.style.display = "block";

    document.getElementById("btn-checkin").disabled = false;
}

function esc(str) {
    if (!str) return "";
    return str.replace(/'/g, "\\'").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// ---------------------------------------------------------------------------
// Check-in (main flow)
// ---------------------------------------------------------------------------

async function doCheckin() {
    const first_name = document.getElementById("first_name").value.trim();
    const last_name = document.getElementById("last_name").value.trim();
    const email = document.getElementById("email").value.trim();
    const company = document.getElementById("company").value.trim();
    const visit_reason = document.getElementById("visit_reason").value.trim();
    const visit_hours = document.getElementById("visit_hours").value;
    const contact_person_id = document.getElementById("contact_person_id").value;

    if (!first_name || !last_name || !email || !contact_person_id) {
        alert("Veuillez remplir tous les champs obligatoires.");
        return;
    }

    showLoading(true);

    try {
        const res = await fetch("/api/checkin", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                first_name,
                last_name,
                email,
                company,
                visit_reason,
                visit_hours: parseInt(visit_hours),
                contact_person_id: parseInt(contact_person_id),
            }),
        });

        const data = await res.json();
        showLoading(false);

        if (data.error) {
            alert("Erreur : " + data.error);
            return;
        }

        // Show QR code
        document.getElementById("qr-image").src = data.qr_url;
        document.getElementById("qr-message").textContent = data.message || "Présentez ce QR code au lecteur Nedap Invite";
        document.getElementById("qr-details").innerHTML = `
            <p>Badge : <span class="badge-number">${data.badge_number}</span></p>
            <p>Valide jusqu'à : ${new Date(data.valid_until).toLocaleTimeString("fr-CH", { hour: "2-digit", minute: "2-digit" })}</p>
            ${data.contact_person ? `<p>Contact : ${data.contact_person}</p>` : ""}
        `;
        goToStep("step-qr");

        // Auto-reset after 60 seconds
        setTimeout(resetKiosk, 60000);

    } catch (e) {
        showLoading(false);
        alert("Erreur de connexion. Veuillez réessayer.");
        console.error("Checkin failed:", e);
    }
}

// ---------------------------------------------------------------------------
// Checkout
// ---------------------------------------------------------------------------

async function doCheckout() {
    const badge = document.getElementById("checkout-badge").value.trim();
    if (!badge) {
        alert("Veuillez saisir votre numéro de badge.");
        return;
    }

    try {
        const res = await fetch("/api/checkout", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ badge_number: badge }),
        });
        const data = await res.json();
        const msgEl = document.getElementById("checkout-message");

        if (data.status === "checked_out") {
            msgEl.innerHTML = '<p style="color:var(--success);font-weight:600;margin-top:16px;">Au revoir ! Votre QR code a été désactivé.</p>';
            setTimeout(resetKiosk, 5000);
        } else {
            msgEl.innerHTML = `<p style="color:var(--danger);margin-top:16px;">${data.error || "Erreur"}</p>`;
        }
    } catch (e) {
        console.error("Checkout failed:", e);
    }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function showLoading(visible) {
    document.getElementById("loading").style.display = visible ? "flex" : "none";
}
