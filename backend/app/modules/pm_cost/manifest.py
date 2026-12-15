"""PM Cost module manifest."""

from app.core.module_loader import InferenceDeclaration, InferenceRole, ModuleManifest

manifest = ModuleManifest(
    name="oe_pm_cost",
    version="0.2.0",
    display_name="PM Cost",
    description="PM Control cost data model, catalogues, budgets, commercial records and financials permissions.",
    author="PM Control Team",
    category="core",
    depends=["oe_projects", "oe_users", "oe_contacts", "oe_documents"],
    optional_depends=[],
    auto_install=True,
    enabled=True,
    inference=InferenceDeclaration(role=InferenceRole.NONE),
)
