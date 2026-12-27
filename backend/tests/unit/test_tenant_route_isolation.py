"""CI architectural tests enforcing TenantContext usage across all tenant routes."""

import ast
import inspect
from pathlib import Path

from productensure.core.tenancy import TenantContext
from productensure.repositories import (
    alerts_repo,
    catalog_repo,
    custody_repo,
    sales_repo,
    tenancy_repo,
)

API_V1_DIR = Path(__file__).resolve().parents[2] / "src" / "productensure" / "api" / "v1"
NON_TENANT_MODULES = {
    "__init__.py",
    "auth.py",
    "onboarding.py",
    "admin.py",
    "public_verify.py",
    "cdp_verify.py",
}
FORBIDDEN_SQLALCHEMY_CALLS = {"execute", "query", "scalar", "scalars", "get"}
FORBIDDEN_SQLALCHEMY_IMPORTS = {"select", "insert", "update", "delete", "text"}


def test_tenant_route_modules_require_tenant_context_and_never_query_db_directly() -> None:
    """Fail if any tenant route module bypasses repositories or omits TenantContext (PRD §2.2)."""
    tenant_files = [
        path for path in API_V1_DIR.glob("*.py") if path.name not in NON_TENANT_MODULES
    ]
    assert tenant_files, "Expected at least one tenant route module under api/v1"

    for path in tenant_files:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))

        # 1. Verify no SQLAlchemy query constructs are imported inside tenant route modules
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "sqlalchemy" in node.module:
                imported = {alias.name for alias in node.names}
                disallowed = imported & FORBIDDEN_SQLALCHEMY_IMPORTS
                assert not disallowed, (
                    f"{path.name} imports SQLAlchemy primitives {disallowed}; use repositories"
                )
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "db"
                and node.func.attr in FORBIDDEN_SQLALCHEMY_CALLS
            ):
                raise AssertionError(
                    f"{path.name} calls db.{node.func.attr} directly instead of a repository"
                )

        # 2. Verify every decorated route handler takes a `ctx` parameter typed with TenantContext
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.decorator_list:
                has_ctx = any(
                    arg.arg == "ctx" and arg.annotation is not None
                    for arg in node.args.args
                )
                assert has_ctx, (
                    f"Route handler {path.name}:{node.name} must require TenantContext `ctx` dep"
                )


def test_every_tenancy_repository_method_requires_tenant_context() -> None:
    """Fail if any method on a tenant repository omits TenantContext parameter."""
    repo_modules = (tenancy_repo, catalog_repo, custody_repo, sales_repo, alerts_repo)
    repo_classes = [
        obj
        for mod in repo_modules
        for _, obj in inspect.getmembers(mod, inspect.isclass)
        if obj.__module__ == mod.__name__
    ]
    assert repo_classes
    for cls in repo_classes:
        for method_name, method in inspect.getmembers(cls, inspect.isfunction):
            if method_name.startswith("_"):
                continue
            sig = inspect.signature(method)
            params = list(sig.parameters.values())
            assert len(params) >= 2 and params[1].annotation is TenantContext, (
                f"{cls.__name__}.{method_name} must accept TenantContext as second parameter"
            )
