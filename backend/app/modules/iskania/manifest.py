"""Payment requests (искания за плащане) module manifest."""

from app.core.module_loader import InferenceDeclaration, InferenceRole, ModuleManifest

manifest = ModuleManifest(
    name="oe_iskania",
    version="0.1.0",
    display_name="Payment Requests",
    display_name_i18n={"bg": "Искания за плащане"},
    description=(
        "Bulgarian payment requests: signed scans in, a reviewed cover with the original pages and "
        "a filled register copy out"
    ),
    author="PM Project Management",
    category="business",
    depends=["oe_users", "oe_projects", "oe_finance"],
    auto_install=True,
    enabled=True,
    inference=InferenceDeclaration(
        role=InferenceRole.CALLS_MODEL,
        what=(
            "Page types, document numbers, parties, dates and monetary amounts with the page each one "
            "was read from, out of scanned invoices, acceptance protocols and settlement sheets an "
            "engineer uploaded to one project; a second, independent money-only reading of each "
            "proposed request; and, when a signed cover is returned, the request number, invoice, "
            "amount and version printed on it"
        ),
        basis=(
            "anthropic_reader.py posts to the provider's Messages endpoint directly, with a key that "
            "belongs to this module alone and the one model the operator configured; it never falls "
            "back to another model or provider. Real uploads reach the provider only while "
            "OE_ISKANIA_ALLOW_EXTERNAL_PROCESSING is on. Nothing the model returns is applied by itself: "
            "money.py recomputes every total with Decimal rules, disagreements between the two readings "
            "and the printed values block issuance, and a person confirms each request before a number, "
            "a cover, a PDF or a register row exists. The model assigns no numbers, writes no workbook "
            "and approves no payment"
        ),
    ),
)
