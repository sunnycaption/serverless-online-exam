#!/usr/bin/env python3
"""Offline validator for infra/template-week1.yaml.

`aws cloudformation validate-template` only checks that a template parses. This
checks the things that actually break a Learner Lab deployment or, worse, that
deploy cleanly and then misbehave:

  1. no YAML aliases (CloudFormation rejects them outright)
  2. every !Ref / !GetAtt / Condition target exists
  3. no IAM role, user, group or policy is created (lab restriction)
  4. no VPC configuration on any function (avoids NAT Gateway charges)
  5. reserved concurrency within the limit of 10, per function and in total: the
     Learner Lab counts running instances for the whole account
  6. Project and Owner tags on every taggable resource
  7. DynamoDB AttributeDefinitions exactly match every key schema
  8. SQS redrive policy present with maxReceiveCount = 3
  9. the grading function's timeout fits inside the queue visibility timeout
 10. each function's environment supplies the config values its code needs
 11. the API's OpenAPI routes match the routes registered in the handlers
 12. every Lambda proxy integration uses httpMethod POST, whatever the route's
     own method: API Gateway reaches Lambda through the Invoke API, which is POST
 13. the one route without a function, GET /app, reads the uploaded page from the
     code bucket and nothing else

Run: python3 infra/validate_template.py
Exit status is 0 when every check passes, 1 otherwise.
"""
import ast
import os
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is required: pip install pyyaml")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.environ.get("CFN_TEMPLATE") or os.path.join(ROOT, "infra", "template-week1.yaml")
SRC = os.path.join(ROOT, "src")
CONCURRENCY_CAP = 10
REQUIRED_TAGS = ("Project", "Owner")

# Resource types that accept Tags and that we therefore insist on tagging.
TAGGABLE = {
    "AWS::DynamoDB::Table",
    "AWS::S3::Bucket",
    "AWS::SQS::Queue",
    "AWS::SNS::Topic",
    "AWS::Lambda::Function",
    "AWS::ApiGateway::Stage",
}
FORBIDDEN_TYPES = {
    "AWS::IAM::Role",
    "AWS::IAM::User",
    "AWS::IAM::Group",
    "AWS::IAM::Policy",
    "AWS::IAM::ManagedPolicy",
    "AWS::IAM::InstanceProfile",
    "AWS::IAM::AccessKey",
}
# config accessor -> environment variable that must be set for it to work.
# Accessors with a safe default are not listed.
CONFIG_ENV = {
    "table_users": "USERS_TABLE",
    "table_exams": "EXAMS_TABLE",
    "table_questions": "QUESTIONS_TABLE",
    "table_submissions": "SUBMISSIONS_TABLE",
    "grading_queue_url": "GRADING_QUEUE_URL",
    "reports_bucket": "REPORTS_BUCKET",
    "get_jwt_secret": "JWT_SECRET_PARAM",
}
PAGE_INTEGRATION = {
    "type": "aws",
    "httpMethod": "GET",
    "credentials": {"Ref": "LabRoleArn"},
    "uri": {"Fn::Sub": "arn:${AWS::Partition}:apigateway:${AWS::Region}:s3:path/"
                       "${CodeBucket}/${CodeKeyWeb}"},
}
FUNCTION_LOGICAL_IDS = {
    "auth": "AuthFunction",
    "exams": "ExamsFunction",
    "submissions": "SubmissionsFunction",
    "grading": "GradingFunction",
    "reports": "ReportsFunction",
}

problems = []
notes = []


def fail(message):
    problems.append(message)


def note(message):
    notes.append(message)


# --- 1. load the template, tolerating CloudFormation's intrinsic tags --------


class CfnLoader(yaml.SafeLoader):
    pass


def _cfn_tag(loader, tag_suffix, node):
    name = "Fn::" + tag_suffix if tag_suffix != "Ref" else "Ref"
    if isinstance(node, yaml.ScalarNode):
        return {name: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {name: loader.construct_sequence(node, deep=True)}
    return {name: loader.construct_mapping(node, deep=True)}


CfnLoader.add_multi_constructor("!", _cfn_tag)


def check_no_aliases(text):
    """CloudFormation documents that aliases and hash merges are unsupported."""
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.split("#")[0]
        if re.search(r"(?<![\w&])&[A-Za-z_][\w-]*\s*$", stripped) or re.search(
            r":\s*\*[A-Za-z_][\w-]*\s*$", stripped
        ):
            fail("line %d declares a YAML anchor or alias, which CloudFormation rejects" % number)
        if "<<:" in stripped:
            fail("line %d uses a YAML hash merge, which CloudFormation rejects" % number)


raw = open(TEMPLATE, encoding="utf-8").read()
check_no_aliases(raw)
try:
    template = yaml.load(raw, Loader=CfnLoader)
except yaml.YAMLError as exc:
    sys.exit("template is not valid YAML: %s" % exc)

resources = template.get("Resources", {})
parameters = template.get("Parameters", {})
conditions = template.get("Conditions", {})
outputs = template.get("Outputs", {})
mappings = template.get("Mappings", {})
note("parsed %d resources, %d parameters, %d outputs" % (len(resources), len(parameters), len(outputs)))


# --- 2. reference integrity -------------------------------------------------

PSEUDO = {
    "AWS::Region", "AWS::AccountId", "AWS::StackName", "AWS::StackId",
    "AWS::Partition", "AWS::URLSuffix", "AWS::NoValue",
}
known_refs = set(resources) | set(parameters) | PSEUDO


def walk(node, visit):
    visit(node)
    if isinstance(node, dict):
        for value in node.values():
            walk(value, visit)
    elif isinstance(node, list):
        for value in node:
            walk(value, visit)


def check_references(node, where):
    def visit(item):
        if not isinstance(item, dict):
            return
        if "Ref" in item and isinstance(item["Ref"], str):
            if item["Ref"] not in known_refs:
                fail("%s references unknown name %r" % (where, item["Ref"]))
        if "Fn::GetAtt" in item:
            target = item["Fn::GetAtt"]
            logical = target.split(".")[0] if isinstance(target, str) else target[0]
            if logical not in resources:
                fail("%s does GetAtt on unknown resource %r" % (where, logical))
        if "Fn::Sub" in item:
            body = item["Fn::Sub"]
            body = body if isinstance(body, str) else body[0]
            for placeholder in re.findall(r"\$\{([^}!][^}]*)\}", body):
                logical = placeholder.split(".")[0].strip()
                if logical not in known_refs:
                    fail("%s has Fn::Sub placeholder %r that resolves to nothing" % (where, placeholder))
        if "Fn::If" in item and isinstance(item["Fn::If"], list):
            name = item["Fn::If"][0]
            if name not in conditions:
                fail("%s uses unknown condition %r" % (where, name))
        if "Fn::FindInMap" in item and isinstance(item["Fn::FindInMap"], list):
            map_name = item["Fn::FindInMap"][0]
            if map_name not in mappings:
                fail("%s uses unknown mapping %r" % (where, map_name))

    walk(node, visit)


for logical_id, resource in resources.items():
    check_references(resource, "resource %s" % logical_id)
    condition = resource.get("Condition")
    if condition and condition not in conditions:
        fail("resource %s has unknown Condition %r" % (logical_id, condition))
for name, output in outputs.items():
    check_references(output, "output %s" % name)
for name, condition in conditions.items():
    check_references(condition, "condition %s" % name)


# --- 3 to 6. Learner Lab and policy checks ----------------------------------

reserved_total = 0
for logical_id, resource in resources.items():
    resource_type = resource.get("Type", "")
    properties = resource.get("Properties", {}) or {}

    if resource_type in FORBIDDEN_TYPES:
        fail("resource %s is of type %s; the Learner Lab forbids creating IAM identities"
             % (logical_id, resource_type))

    if resource_type == "AWS::Lambda::Function":
        if "VpcConfig" in properties:
            fail("function %s has VpcConfig; that would require a NAT Gateway for AWS API access"
                 % logical_id)
        if properties.get("Layers"):
            fail("function %s uses a Lambda layer; the project is meant to deploy as a plain zip"
                 % logical_id)
        role = properties.get("Role")
        if not (isinstance(role, dict) and role.get("Ref") == "LabRoleArn"):
            fail("function %s does not use the LabRoleArn parameter as its role" % logical_id)
        reserved = properties.get("ReservedConcurrentExecutions")
        if reserved is None:
            fail("function %s has no ReservedConcurrentExecutions; concurrency would be unbounded"
                 % logical_id)
        elif isinstance(reserved, dict) and "Ref" in reserved:
            spec = parameters.get(reserved["Ref"], {})
            for field in ("Default", "MaxValue"):
                value = spec.get(field)
                if value is not None and float(value) > CONCURRENCY_CAP:
                    fail("parameter %s has %s %s, above the limit of %d"
                         % (reserved["Ref"], field, value, CONCURRENCY_CAP))
            reserved_total += int(spec.get("Default", 0))
            if spec.get("MaxValue") is None:
                fail("parameter %s has no MaxValue, so the limit of %d is not enforced"
                     % (reserved["Ref"], CONCURRENCY_CAP))
        elif isinstance(reserved, int):
            reserved_total += reserved

    if resource_type in TAGGABLE:
        tags = properties.get("Tags") or []
        present = {tag.get("Key") for tag in tags if isinstance(tag, dict)}
        missing = [tag for tag in REQUIRED_TAGS if tag not in present]
        if missing:
            fail("resource %s is missing required tag(s): %s" % (logical_id, ", ".join(missing)))

    if resource_type == "AWS::S3::Bucket":
        block = properties.get("PublicAccessBlockConfiguration") or {}
        for setting in ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls",
                        "RestrictPublicBuckets"):
            if block.get(setting) is not True:
                fail("bucket %s does not set %s to true" % (logical_id, setting))
        if not properties.get("BucketEncryption"):
            fail("bucket %s has no default encryption" % logical_id)

    if resource_type == "AWS::DynamoDB::Table":
        declared = {
            definition["AttributeName"]
            for definition in properties.get("AttributeDefinitions", [])
        }
        used = {entry["AttributeName"] for entry in properties.get("KeySchema", [])}
        for index in properties.get("GlobalSecondaryIndexes", []) or []:
            used |= {entry["AttributeName"] for entry in index.get("KeySchema", [])}
        # CloudFormation fails the stack on either mismatch, so catch both here.
        if used - declared:
            fail("table %s uses key attribute(s) %s that are not in AttributeDefinitions"
                 % (logical_id, ", ".join(sorted(used - declared))))
        if declared - used:
            fail("table %s declares attribute(s) %s that no key schema uses"
                 % (logical_id, ", ".join(sorted(declared - used))))
        if properties.get("BillingMode") != "PAY_PER_REQUEST":
            note("table %s is not on-demand billing; it will cost money while idle" % logical_id)

    if resource_type == "AWS::SQS::Queue" and "dlq" not in logical_id.lower():
        redrive = properties.get("RedrivePolicy")
        if not redrive:
            fail("queue %s has no RedrivePolicy, so failed messages are lost" % logical_id)
        elif redrive.get("maxReceiveCount") != 3:
            fail("queue %s has maxReceiveCount %r; the design calls for 3"
                 % (logical_id, redrive.get("maxReceiveCount")))

if reserved_total > CONCURRENCY_CAP:
    fail("reserved concurrency adds up to %d across all functions, above the limit of %d"
         % (reserved_total, CONCURRENCY_CAP))


# --- 9. consumer timeout vs visibility timeout ------------------------------

queue = resources.get("GradingQueue", {}).get("Properties", {})
worker = resources.get("GradingFunction", {}).get("Properties", {})
visibility = queue.get("VisibilityTimeout")
timeout = worker.get("Timeout")
if isinstance(visibility, int) and isinstance(timeout, int):
    if visibility < timeout:
        fail("queue visibility timeout %ds is below the worker timeout %ds, so a slow message "
             "would be redelivered while still being processed" % (visibility, timeout))
    elif visibility < timeout * 6:
        note("visibility timeout %ds is under the recommended 6x the worker timeout (%ds)"
             % (visibility, timeout * 6))
    else:
        note("visibility timeout %ds is %.0fx the worker timeout %ds"
             % (visibility, visibility / timeout, timeout))


# --- 10 and 11. cross-check the template against the source code ------------


def config_accessors(source_path, seen=None):
    """config.* accessors used by a module and by the common modules it imports."""
    seen = seen if seen is not None else set()
    if source_path in seen or not os.path.exists(source_path):
        return set()
    seen.add(source_path)
    tree = ast.parse(open(source_path, encoding="utf-8").read())
    found = set()
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "config":
                found.add(node.attr)
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "common":
                imported |= {alias.name for alias in node.names}
            elif node.module.startswith("common."):
                imported.add(node.module.split(".", 1)[1])
    for module in imported:
        found |= config_accessors(os.path.join(SRC, "common", module + ".py"), seen)
    return found


def declared_routes(source_path):
    """Routes registered via Router().add("METHOD", "/path", fn)."""
    tree = ast.parse(open(source_path, encoding="utf-8").read())
    routes = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add"
            and len(node.args) >= 2
        ):
            # literal_eval, not ast.Constant: Python 3.7 (the Learner Lab terminal) parses strings as ast.Str
            try:
                method, path = ast.literal_eval(node.args[0]), ast.literal_eval(node.args[1])
            except ValueError:
                continue
            if isinstance(method, str) and isinstance(path, str):
                routes.add((method.upper(), path))
    return routes


code_routes = {}
for name, logical_id in FUNCTION_LOGICAL_IDS.items():
    handler_path = os.path.join(SRC, name, "handler.py")
    if not os.path.exists(handler_path):
        fail("missing source file for %s: %s" % (logical_id, handler_path))
        continue

    properties = resources.get(logical_id, {}).get("Properties", {})
    environment = ((properties.get("Environment") or {}).get("Variables") or {})
    needed = {
        CONFIG_ENV[accessor]
        for accessor in config_accessors(handler_path)
        if accessor in CONFIG_ENV
    }
    for variable in sorted(needed):
        if variable == "JWT_SECRET_PARAM":
            if "JWT_SECRET_PARAM" not in environment and "JWT_SECRET" not in environment:
                fail("function %s needs the JWT key but its environment sets neither "
                     "JWT_SECRET_PARAM nor JWT_SECRET" % logical_id)
        elif variable not in environment:
            fail("function %s reads config.%s but %s is not in its environment"
                 % (logical_id, variable.lower(), variable))

    unused = set(environment) - needed - {
        "JWT_ISSUER", "JWT_AUDIENCE", "JWT_TTL_SECONDS", "PBKDF2_ITERATIONS",
        "STAGE", "LOG_LEVEL", "ALERTS_TOPIC_ARN", "JWT_SECRET_PARAM",
        "SUBMISSION_TTL_DAYS", "MAX_BODY_BYTES", "JWT_LEEWAY_SECONDS",
        "ADMIN_CODE_PARAM", "ADMIN_REGISTRATION_CODE",
    }
    for variable in sorted(unused):
        note("function %s sets %s but no code path reads it" % (logical_id, variable))

    for method, route in declared_routes(handler_path):
        code_routes[(method, route)] = logical_id

api_paths = (
    (resources.get("RestApi", {}).get("Properties", {}).get("Body", {}) or {}).get("paths", {}) or {}
)
api_routes = {}
for route, operations in api_paths.items():
    for method, operation in operations.items():
        if method.lower() not in ("get", "post", "put", "patch", "delete"):
            continue
        integration = operation.get("x-amazon-apigateway-integration", {})
        if (method.lower(), route) == ("get", "/app"):
            for key, expected in PAGE_INTEGRATION.items():
                if integration.get(key) != expected:
                    fail("GET /app: %s is %r but must be %r" % (key, integration.get(key), expected))
            continue
        uri = integration.get("uri", {})
        uri = uri.get("Fn::Sub", "") if isinstance(uri, dict) else str(uri)
        if (str(integration.get("type", "")).lower() == "aws_proxy"
                and str(integration.get("httpMethod", "")).upper() != "POST"):
            fail("%s %s: Lambda proxy integration httpMethod is %r but must be POST "
                 "(Lambda is invoked through the POST-only Invoke API)"
                 % (method.upper(), route, integration.get("httpMethod")))
        match = re.search(r"\$\{(\w+Function)\.Arn\}", uri)
        api_routes[(method.upper(), route)] = match.group(1) if match else "?"

for key in sorted(set(code_routes) - set(api_routes)):
    fail("handler %s registers %s %s but the API does not expose it"
         % (code_routes[key], key[0], key[1]))
for key in sorted(set(api_routes) - set(code_routes)):
    fail("the API exposes %s %s but no handler registers it; it would return 404"
         % (key[0], key[1]))
for key in sorted(set(api_routes) & set(code_routes)):
    if api_routes[key] != code_routes[key]:
        fail("%s %s is routed to %s but is implemented in %s"
             % (key[0], key[1], api_routes[key], code_routes[key]))
note("cross-checked %d API routes against the handlers" % len(api_routes))


# --- report -----------------------------------------------------------------

print("=" * 72)
print("CloudFormation template validation: infra/template-week1.yaml")
print("=" * 72)
for message in notes:
    print("  note    %s" % message)
if problems:
    print()
    for message in problems:
        print("  PROBLEM %s" % message)
    print("\n%d problem(s) found." % len(problems))
    sys.exit(1)
print("\nAll checks passed.")
