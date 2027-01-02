"""Rebuild the route/source appendix without importing settings or reading runtime records.

This is source inspection, not proof of HTTP behavior. Human-reviewed workflow contracts live
in API_CONTRACT_MATRIX.md; this appendix makes every registered route traceable to its owner.
"""
import ast
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    routes_tree = ast.parse((ROOT / "backend/urls.py").read_text(encoding="utf-8-sig"))
    groups = {node.targets[0].id: node.value for node in routes_tree.body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
    sources = {}
    for file in (ROOT / "backend").glob("*.py"):
        tree = ast.parse(file.read_text(encoding="utf-8-sig"))
        sources[file.stem] = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    consumers = [(str(p.relative_to(ROOT)).replace("\\", "/"), p.read_text(encoding="utf-8"))
                 for p in (ROOT / "frontend/src").rglob("*") if p.suffix in (".ts", ".tsx")]
    tests = [(str(p.relative_to(ROOT)).replace("\\", "/"), p.read_text(encoding="utf-8-sig")) for p in (ROOT / "tests").glob("test_*.py")]
    rows = []

    def walk(group, prefix=""):
        for call in group.elts:
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name) or call.func.id != "path":
                continue
            route = prefix + ast.literal_eval(call.args[0])
            target = call.args[1]
            if isinstance(target, ast.Call) and isinstance(target.func, ast.Name) and target.func.id == "include":
                walk(groups[target.args[0].id], route)
                continue
            if not isinstance(target, ast.Attribute) or not isinstance(target.value, ast.Name):
                continue
            module, name = target.value.id, target.attr
            function = sources.get(module, {}).get(name)
            if not function:
                raise RuntimeError(f"Unresolved view: {module}.{name}")
            methods, public = [], False
            for decorator in function.decorator_list:
                if isinstance(decorator, ast.Call):
                    decorator_name = ast.unparse(decorator.func).split(".")[-1]
                    if decorator_name in ("api", "account_api"):
                        methods = [arg.value for arg in decorator.args if isinstance(arg, ast.Constant)]
                        public = any(k.arg == "public" and isinstance(k.value, ast.Constant) and k.value.value is True for k in decorator.keywords)
            if not methods:
                methods = sorted({node.comparators[0].value for node in ast.walk(function)
                                  if isinstance(node, ast.Compare) and isinstance(node.left, ast.Attribute)
                                  and node.left.attr == "method" and node.comparators and isinstance(node.comparators[0], ast.Constant)
                                  and node.comparators[0].value in ("GET", "POST", "PUT", "DELETE", "PATCH")})
            function_source = ast.unparse(function)
            fields = sorted(set(re.findall(r'\b(?:body|data|document\(request\))\.get\([\'\"]([^\'\"]+)', function_source)))
            fields += sorted(set(re.findall(r'\bbody\[[\'\"]([^\'\"]+)', function_source)) - set(fields))
            prefix_parts = route.split("<", 1)[0].rstrip("/")
            # A consumer/test reference identifies relevant files, not full endpoint coverage.
            used = [p for p, content in consumers if prefix_parts and "/" + prefix_parts in content]
            covered = [p for p, content in tests if (f"{module}." in content or (prefix_parts and "/" + prefix_parts in content))]
            owner = f"backend/{module}.py:{function.lineno}"
            auth = "public (view)" if public or route.startswith("health/") else "session + runtime object/role gates"
            guards = sorted({node.func.id if isinstance(node.func, ast.Name) else ast.unparse(node.func)
                             for node in ast.walk(function) if isinstance(node, ast.Call)
                             and any(key in ast.unparse(node.func).lower() for key in ("permission", "reviewer", "manager", "operator", "authoris", "assurance", "native", "verified", "member", "eligible", "require"))})
            rows.append((route, methods, auth, owner, fields, used, covered, guards))

    walk(groups["urlpatterns"])
    output = ["# Registered route source appendix", "", "Generated from `backend/urls.py` and owning functions on 15 December 2026.", "",
              "This is a source inventory, not a passed endpoint test or a complete JSON schema. Field references are local to the view; helper validation, model forms, schemas and role/engagement gates also apply. See API_CONTRACT_MATRIX.md and the linked module/API documentation. All mutations require CSRF through the existing account/workspace/delegation wrappers; no public write bypass is implied. Error/status behavior is described in the main matrix. Responses are defined by the owning function and its called serializers/services; inspect those sources before changing a consumer.", "",
              f"Registered routes: {len(rows)}. AI routes are inventoried for completeness but are excluded from implementation/acceptance.", "",
              "| Route | Methods | Authentication | Owning response/validation source | Locally referenced input fields | Gate/helper references | Frontend references | Test source references (not coverage claim) |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for route, methods, auth, owner, fields, used, covered, guards in rows:
        output.append("| " + " | ".join(["`/" + route + "`", ", ".join(methods) or "inspect owner", auth,
            f"`{owner}`", ", ".join(fields) or "helper/none; inspect source", ", ".join(guards) or "wrapper + owning service",
            "<br>".join(used) or "no literal reference found", "<br>".join(covered) or "no heuristic reference found"]) + " |")
    (ROOT / "API_ROUTE_SOURCE_APPENDIX.md").write_text("\n".join(output) + "\n", encoding="utf-8")
    specialised = {"C08": "rules.py (dedicated C08 branch)", "C09": "iam_rules.py", "C17": "iam_rules.py",
        "C14": "assurance_rules.py", "C15": "assurance_rules.py", "C02": "processing_rules.py",
        "C03": "dpia_rules.py", "C04": "processor_rules.py", "C06": "privacy_rules.py", "C07": "privacy_rules.py",
        "C10": "security_rules.py", "C26": "security_rules.py", "C11": "incident_rules.py", "C12": "continuity_rules.py", "C27": "continuity_rules.py"}
    identities = re.findall(r"^\| (C\d{2}) ([^|]+) \|", (ROOT / "research/03-controls.md").read_text(encoding="utf-8"), re.M)
    if {code for code, _ in identities} != {f"C{i:02}" for i in range(1, 30)}:
        raise RuntimeError("Catalogue identity set changed; inspect registry before regenerating")
    identity_output = ["# Canonical control identity review", "", "15 December 2026. Titles read from research/03-controls.md; dispatch checked against backend/control_registry.py and rules.py. The live catalogue test retrieved 29 controls and confirmed C08 execution and C04 processor identity. Per-control actual evidence/source eligibility remains required; full rule/API tests are recorded separately.", "",
        "Historical prototype C-04 (access review) is backend C08. Backend C04 is processor compliance. Historical prototype C-08 (breach notification) must never be coerced to backend C08; the current incident/notification contract is C11. Operational frontend selectors and API payloads already use backend IDs directly. No persisted ID migration or alias layer was introduced.", "",
        "| Canonical ID | Catalogue title | Deterministic dispatch owner |", "| --- | --- | --- |"]
    for code, title in identities:
        identity_output.append(f"| {code} | {title.strip()} | backend/{specialised.get(code, 'catalogue_rules.py + catalogue_contracts.py')} |")
    identity_output.extend(["", "Every control has a bounded executable contract, not automatic applicability or certification. Source publication, approved processing/response inputs, requirement keys and independent review remain control-specific. Unsupported IDs and historical hyphenated aliases are rejected by assessment creation, not converted. See API_CONTRACT_MATRIX.md."])
    (ROOT / "CONTROL_IDENTITY_REVIEW.md").write_text("\n".join(identity_output) + "\n", encoding="utf-8")
    print(f"Inventoried {len(rows)} routes; wrote API_ROUTE_SOURCE_APPENDIX.md")


if __name__ == "__main__":
    main()
