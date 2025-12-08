"""
AEOS Visitor Service — SOAP web services for visitor lifecycle.

Encapsulates all AEOS SOAP operations required for the visitor kiosk:

    addVisitor              → Create VisitorInfo
    findVisitor             → Search existing visitors
    addIdentifier           → Assign QR code (CarrierIdentifierData)
    addCarrierAuthorisation → Assign template to visitor
    findEmployee            → Search contact persons
    findTemplate            → List authorisation templates
    findIdentifierType      → Discover QR/Invite identifier type
    blockIdentifier         → Block QR code on checkout

AEOS WSDL data types:

    VisitorInfo (extends PersonInfo extends CarrierInfo):
        Id, LastName, FirstName, Email, PhoneNo, MobilePhoneNo,
        Company, ContactPersonId, ContactPersonIds, GuideIds,
        PersonToVisitId, ArrivalDateTime, LeaveDateTime, CarrierType

    CarrierIdentifierData:
        CarrierId (long), IdentifierType (long), BadgeNumber (string)

    IdentifierTypeInfo:
        Id (long), Name (string), IdentificationType (string),
        MinimumValue (string), MaximumValue (string), Mapped (boolean)

    IdentifierInfo:
        Id (long), IdentifierType (long), BadgeNumber (string),
        Blocked (boolean), Status (int)

    TemplateInfo:
        Id (long), Name (string), Description (string)

    EmployeeInfo (extends PersonInfo):
        ContactPersonId, DepartmentId
"""

import logging
import os
import random
import string
from datetime import datetime
from typing import Optional

from zeep import Client as SoapClient
from zeep.transports import Transport
from requests import Session as RequestsSession

logger = logging.getLogger("aeos-visitor")


class AeosVisitorService:
    """AEOS SOAP client specialized for visitor kiosk operations."""

    def __init__(self):
        self.wsdl_url = os.getenv("AEOS_WSDL_URL", "https://localhost:8443/aeosws?wsdl")
        self.username = os.getenv("AEOS_WS_USER", "")
        self.password = os.getenv("AEOS_WS_PASSWORD", "")
        self.verify_ssl = os.getenv("AEOS_WS_VERIFY_SSL", "false").lower() in ("true", "1")

        # QR Code / Nedap Invite identifier type ID in AEOS
        # This must match the IdentifierType configured for the Invite reader
        self.qr_identifier_type_id = int(os.getenv("AEOS_QR_IDENTIFIER_TYPE_ID", "0"))

        # Default visitor authorisation template
        self.visitor_template_name = os.getenv("AEOS_VISITOR_TEMPLATE", "Visitor Standard")

        self._client: Optional[SoapClient] = None

    def _get_client(self) -> SoapClient:
        """Create or return cached Zeep SOAP client."""
        if self._client is None:
            session = RequestsSession()
            session.verify = self.verify_ssl
            if self.username:
                session.auth = (self.username, self.password)
            transport = Transport(session=session, timeout=15, operation_timeout=15)
            self._client = SoapClient(wsdl=self.wsdl_url, transport=transport)
            logger.info("AEOS SOAP client connected: %s", self.wsdl_url)
        return self._client

    def test_connection(self) -> bool:
        """Test AEOS SOAP connectivity."""
        try:
            self._get_client()
            return True
        except Exception as exc:
            logger.error("AEOS connection failed: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Visitor creation
    # ------------------------------------------------------------------

    def create_visitor(
        self,
        last_name: str,
        first_name: str,
        email: str,
        company: str,
        contact_person_id: int,
        arrival: datetime,
        leave: datetime,
    ) -> Optional[int]:
        """
        Create a visitor in AEOS via addVisitor SOAP operation.

        WSDL VisitorInfo fields used:
            LastName, FirstName, Email, Company,
            ContactPersonId, ArrivalDateTime, LeaveDateTime

        Returns the AEOS CarrierId, or None on failure.
        """
        client = self._get_client()
        try:
            visitor_info = {
                "LastName": last_name,
                "FirstName": first_name,
                "Email": email,
                "Company": company,
                "ContactPersonId": contact_person_id,
                "ArrivalDateTime": arrival,
                "LeaveDateTime": leave,
            }

            result = client.service.addVisitor(VisitorInfo=visitor_info)
            carrier_id = getattr(result, "Id", None)

            logger.info(
                "addVisitor: %s %s (%s) → CarrierId=%s, Contact=%d",
                first_name, last_name, email, carrier_id, contact_person_id,
            )
            return carrier_id

        except Exception as exc:
            logger.error("addVisitor failed: %s", exc)
            return None

    def find_existing_visitor(self, email: str, date: datetime) -> Optional[dict]:
        """
        Check if a visitor with this email is already registered for today.

        Uses SOAP findVisitor with email search.
        """
        client = self._get_client()
        try:
            result = client.service.findVisitor(
                VisitorSearchInfo={
                    "VisitorInfo": {"Email": email},
                    "SearchRange": {"startRecordNo": 0, "nrOfRecords": 5},
                }
            )
            if result:
                for vis in result:
                    arrival = getattr(vis, "ArrivalDateTime", None)
                    leave = getattr(vis, "LeaveDateTime", None)
                    if arrival and leave:
                        if arrival.date() <= date.date() <= leave.date():
                            return {
                                "carrier_id": getattr(vis, "Id", None),
                                "last_name": getattr(vis, "LastName", ""),
                                "first_name": getattr(vis, "FirstName", ""),
                                "badge_number": self._get_carrier_badge(getattr(vis, "Id", 0)),
                            }
            return None
        except Exception as exc:
            logger.error("findVisitor failed for %s: %s", email, exc)
            return None

    def _get_carrier_badge(self, carrier_id: int) -> str:
        """Get the QR badge number assigned to a carrier."""
        client = self._get_client()
        try:
            result = client.service.findIdentifier(
                AssignedIdentifierSearch={
                    "CarrierId": carrier_id,
                }
            )
            if result:
                for ident in result:
                    if getattr(ident, "IdentifierType", None) == self.qr_identifier_type_id:
                        return getattr(ident, "BadgeNumber", "")
            return ""
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # QR Code / Identifier management
    # ------------------------------------------------------------------

    def assign_qr_identifier(self, carrier_id: int) -> Optional[str]:
        """
        Generate and assign a QR code identifier to a visitor.

        Uses SOAP addIdentifier with CarrierIdentifierData:
            CarrierId:       The AEOS carrier ID
            IdentifierType:  The QR code / Nedap Invite type ID
            BadgeNumber:     A unique numeric code for the QR

        The BadgeNumber is a unique 10-digit code that will be encoded
        into the QR image. The Nedap Invite reader decodes this and
        matches it against the AEOS identifier database.

        Returns the generated BadgeNumber, or None on failure.
        """
        badge_number = self._generate_badge_number()
        client = self._get_client()

        try:
            client.service.addIdentifier(
                IdentifierAdd={
                    "CarrierId": carrier_id,
                    "IdentifierType": self.qr_identifier_type_id,
                    "BadgeNumber": badge_number,
                }
            )
            logger.info(
                "addIdentifier: CarrierId=%d, Type=%d, Badge=%s",
                carrier_id, self.qr_identifier_type_id, badge_number,
            )
            return badge_number

        except Exception as exc:
            logger.error("addIdentifier failed for CarrierId=%d: %s", carrier_id, exc)
            return None

    def block_identifier(self, badge_number: str) -> bool:
        """
        Block a QR code identifier in AEOS (visitor checkout).

        Uses SOAP blockIdentifier (IdentifierBlockData):
            IdentifierType, BadgeNumber, Reason
        """
        client = self._get_client()
        try:
            client.service.blockIdentifier(
                IdentifierBlock={
                    "IdentifierType": self.qr_identifier_type_id,
                    "BadgeNumber": badge_number,
                    "Reason": 1,  # Block reason ID (configurable in AEOS)
                }
            )
            logger.info("blockIdentifier: Badge=%s blocked", badge_number)
            return True
        except Exception as exc:
            logger.error("blockIdentifier failed for %s: %s", badge_number, exc)
            return False

    @staticmethod
    def _generate_badge_number() -> str:
        """
        Generate a unique badge number for the QR code.

        Format: 10-digit numeric string prefixed with 'V' for visitor.
        The exact format depends on the AEOS IdentifierType configuration
        (MinimumValue, MaximumValue, IdentificationType).
        """
        digits = "".join(random.choices(string.digits, k=10))
        return f"V{digits}"

    # ------------------------------------------------------------------
    # Authorisation
    # ------------------------------------------------------------------

    def assign_visitor_template(self, carrier_id: int) -> bool:
        """
        Assign the visitor authorisation template to a carrier.

        First resolves the template ID by name using findTemplate,
        then calls addCarrierAuthorisation.
        """
        template = self._find_template_by_name(self.visitor_template_name)
        if not template:
            logger.warning("Template '%s' not found in AEOS", self.visitor_template_name)
            return False

        client = self._get_client()
        try:
            client.service.addCarrierAuthorisation({
                "CarrierId": carrier_id,
                "TemplateId": template["Id"],
            })
            logger.info(
                "addCarrierAuthorisation: CarrierId=%d, Template='%s' (Id=%d)",
                carrier_id, template["Name"], template["Id"],
            )
            return True
        except Exception as exc:
            logger.error("addCarrierAuthorisation failed: %s", exc)
            return False

    def _find_template_by_name(self, name: str) -> Optional[dict]:
        """Find an authorisation template by name."""
        templates = self.list_templates()
        for t in templates:
            if t["Name"].lower() == name.lower():
                return t
        return None

    # ------------------------------------------------------------------
    # Employee / contact person search
    # ------------------------------------------------------------------

    def search_employees(self, query: str) -> list[dict]:
        """
        Search AEOS employees by name for contact person selection.

        Uses SOAP findEmployee with EmployeeInfo.LastName search.
        Returns list of EmployeeInfo dicts.
        """
        client = self._get_client()
        try:
            result = client.service.findEmployee(
                EmployeeSearchInfo={
                    "EmployeeInfo": {"LastName": f"{query}*"},
                    "SearchRange": {"startRecordNo": 0, "nrOfRecords": 20},
                }
            )
            employees = []
            if result:
                for emp in result:
                    employees.append({
                        "Id": getattr(emp, "Id", None),
                        "LastName": getattr(emp, "LastName", ""),
                        "FirstName": getattr(emp, "FirstName", ""),
                        "Email": getattr(emp, "Email", ""),
                        "PhoneNo": getattr(emp, "PhoneNo", ""),
                        "DepartmentId": getattr(emp, "DepartmentId", None),
                    })
            return employees
        except Exception as exc:
            logger.error("findEmployee failed: %s", exc)
            return []

    def get_employee_by_id(self, carrier_id: int) -> Optional[dict]:
        """Get a single employee by AEOS CarrierId."""
        client = self._get_client()
        try:
            result = client.service.findEmployee(
                EmployeeSearchInfo={
                    "EmployeeInfo": {"Id": carrier_id},
                    "SearchRange": {"startRecordNo": 0, "nrOfRecords": 1},
                }
            )
            if result:
                emp = result[0]
                return {
                    "Id": getattr(emp, "Id", None),
                    "LastName": getattr(emp, "LastName", ""),
                    "FirstName": getattr(emp, "FirstName", ""),
                    "Email": getattr(emp, "Email", ""),
                }
            return None
        except Exception as exc:
            logger.error("findEmployee by Id failed: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def list_templates(self) -> list[dict]:
        """List all authorisation templates (SOAP findTemplate)."""
        client = self._get_client()
        try:
            result = client.service.findTemplate(
                TemplateSearchInfo={"Name": "*"}
            )
            return [
                {
                    "Id": getattr(t, "Id", None),
                    "Name": getattr(t, "Name", ""),
                    "Description": getattr(t, "Description", ""),
                }
                for t in (result or [])
            ]
        except Exception as exc:
            logger.error("findTemplate failed: %s", exc)
            return []

    def list_identifier_types(self) -> list[dict]:
        """
        List all identifier types (SOAP findIdentifierType).

        Returns IdentifierTypeInfo: Id, Name, IdentificationType,
        MinimumValue, MaximumValue, Mapped.
        """
        client = self._get_client()
        try:
            result = client.service.findIdentifierType(
                IdentifierTypeSearchInfo={"Name": "*"}
            )
            return [
                {
                    "Id": getattr(t, "Id", None),
                    "Name": getattr(t, "Name", ""),
                    "IdentificationType": getattr(t, "IdentificationType", ""),
                    "MinimumValue": getattr(t, "MinimumValue", ""),
                    "MaximumValue": getattr(t, "MaximumValue", ""),
                    "Mapped": getattr(t, "Mapped", False),
                }
                for t in (result or [])
            ]
        except Exception as exc:
            logger.error("findIdentifierType failed: %s", exc)
            return []
