"""In-memory stand-ins for DynamoDB, SQS, S3, SNS and SSM.

The point of these is that the real handler code runs unchanged in the test
suite: the same UpdateExpressions, ConditionExpressions, ProjectionExpressions
and GSI queries that run against AWS are interpreted here. That makes the tests
meaningful rather than decorative - for example, the test that proves
answerIndex never reaches a student passes only because this fake actually
honours ProjectionExpression.

The supported subset is exactly what the application uses; anything outside it
raises NotImplementedError rather than silently doing the wrong thing.
"""
import copy
import decimal
import json
import re
import uuid


class ConditionalCheckFailed(Exception):
    def __init__(self, message="The conditional request failed"):
        super().__init__(message)
        self.response = {"Error": {"Code": "ConditionalCheckFailedException", "Message": message}}


class TransactionCanceled(Exception):
    def __init__(self, reasons):
        super().__init__("Transaction cancelled")
        self.response = {
            "Error": {"Code": "TransactionCanceledException", "Message": "Transaction cancelled"},
            "CancellationReasons": reasons,
        }


class SimulatedServiceError(Exception):
    """Used to exercise the transient-failure path."""

    def __init__(self, message="simulated throttling"):
        super().__init__(message)
        self.response = {"Error": {"Code": "ProvisionedThroughputExceededException"}}


def _resolve(name, names):
    return names.get(name, name) if name.startswith("#") else name


def _evaluate_condition(expression, item, names, values):
    """Supports attribute_exists / attribute_not_exists / '=' joined by AND."""
    if not expression:
        return True
    for clause in re.split(r"\s+AND\s+", expression.strip(), flags=re.IGNORECASE):
        clause = clause.strip()
        match = re.fullmatch(r"attribute_not_exists\(\s*([#\w]+)\s*\)", clause)
        if match:
            if _resolve(match.group(1), names) in item:
                return False
            continue
        match = re.fullmatch(r"attribute_exists\(\s*([#\w]+)\s*\)", clause)
        if match:
            if _resolve(match.group(1), names) not in item:
                return False
            continue
        match = re.fullmatch(r"([#\w]+)\s*=\s*(:\w+)", clause)
        if match:
            attribute = _resolve(match.group(1), names)
            if item.get(attribute) != values[match.group(2)]:
                return False
            continue
        raise NotImplementedError("condition clause not supported: %r" % clause)
    return True


def _apply_update(expression, item, names, values):
    expression = expression.strip()
    if not expression.upper().startswith("SET "):
        raise NotImplementedError("only SET updates are supported: %r" % expression)
    body = expression[4:]
    # Split on commas that are not inside parentheses.
    assignments, depth, current = [], 0, ""
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            assignments.append(current)
            current = ""
        else:
            current += char
    assignments.append(current)

    for assignment in assignments:
        target, _, rhs = assignment.partition("=")
        attribute = _resolve(target.strip(), names)
        rhs = rhs.strip()
        match = re.fullmatch(r"if_not_exists\(\s*([#\w]+)\s*,\s*(:\w+)\s*\)\s*\+\s*(:\w+)", rhs)
        if match:
            base_attr = _resolve(match.group(1), names)
            base = item.get(base_attr, values[match.group(2)])
            item[attribute] = _as_number(base) + _as_number(values[match.group(3)])
            continue
        match = re.fullmatch(r"(:\w+)\s*\+\s*(:\w+)", rhs)
        if match:
            item[attribute] = _as_number(values[match.group(1)]) + _as_number(values[match.group(2)])
            continue
        match = re.fullmatch(r":\w+", rhs)
        if match:
            item[attribute] = copy.deepcopy(values[rhs])
            continue
        raise NotImplementedError("update right-hand side not supported: %r" % rhs)
    return item


def _as_number(value):
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else value
    return value


def _project(item, projection, names):
    if not projection:
        return copy.deepcopy(item)
    wanted = [_resolve(part.strip(), names) for part in projection.split(",")]
    return {key: copy.deepcopy(value) for key, value in item.items() if key in wanted}


class FakeTable:
    """One DynamoDB table. indexes maps index name -> (partition key, sort key)."""

    def __init__(self, name, partition_key, sort_key=None, indexes=None):
        """indexes maps index name -> (partition key, sort key, projected attrs).

        projected attrs is None for ProjectionType ALL, or a set of attribute
        names for ProjectionType INCLUDE. Modelling this matters: reading an
        attribute the real GSI does not project would pass a test against a
        naive fake and then fail in production with a KeyError.
        """
        self.name = name
        self.partition_key = partition_key
        self.sort_key = sort_key
        self.indexes = {
            index: (spec[0], spec[1], spec[2] if len(spec) > 2 else None)
            for index, spec in (indexes or {}).items()
        }
        self.items = {}
        self.calls = {"get": 0, "put": 0, "update": 0, "query": 0}
        self.fail_next_update = False

    # --- helpers ---------------------------------------------------------
    def _key_of(self, item):
        return (item[self.partition_key], item.get(self.sort_key) if self.sort_key else None)

    def _key_from(self, key):
        return (key[self.partition_key], key.get(self.sort_key) if self.sort_key else None)

    def seed(self, item):
        self.items[self._key_of(item)] = copy.deepcopy(item)

    # --- API surface used by the application -----------------------------
    def get_item(self, Key, ConsistentRead=False, ProjectionExpression=None,
                 ExpressionAttributeNames=None):
        self.calls["get"] += 1
        item = self.items.get(self._key_from(Key))
        if item is None:
            return {}
        return {"Item": _project(item, ProjectionExpression, ExpressionAttributeNames or {})}

    def put_item(self, Item, ConditionExpression=None, ExpressionAttributeNames=None,
                 ExpressionAttributeValues=None):
        self.calls["put"] += 1
        existing = self.items.get(self._key_of(Item), {})
        if not _evaluate_condition(ConditionExpression, existing,
                                   ExpressionAttributeNames or {}, ExpressionAttributeValues or {}):
            raise ConditionalCheckFailed()
        self.items[self._key_of(Item)] = copy.deepcopy(Item)
        return {}

    def update_item(self, Key, UpdateExpression, ConditionExpression=None,
                    ExpressionAttributeNames=None, ExpressionAttributeValues=None,
                    ReturnValues="NONE"):
        self.calls["update"] += 1
        if self.fail_next_update:
            self.fail_next_update = False
            raise SimulatedServiceError()
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        key = self._key_from(Key)
        item = self.items.get(key, dict(Key))
        if not _evaluate_condition(ConditionExpression, item, names, values):
            raise ConditionalCheckFailed()
        updated = _apply_update(UpdateExpression, copy.deepcopy(item), names, values)
        self.items[key] = updated
        return {"Attributes": copy.deepcopy(updated)} if ReturnValues != "NONE" else {}

    def query(self, KeyConditionExpression, ExpressionAttributeValues=None,
              ExpressionAttributeNames=None, IndexName=None, ProjectionExpression=None,
              ScanIndexForward=True, Limit=None, ExclusiveStartKey=None, ConsistentRead=False):
        self.calls["query"] += 1
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        projected = None
        if IndexName:
            if IndexName not in self.indexes:
                raise NotImplementedError("unknown index %r on %s" % (IndexName, self.name))
            partition_key, sort_key, projected = self.indexes[IndexName]
        else:
            partition_key, sort_key = self.partition_key, self.sort_key

        match = re.fullmatch(r"([#\w]+)\s*=\s*(:\w+)", KeyConditionExpression.strip())
        if not match:
            raise NotImplementedError("key condition not supported: %r" % KeyConditionExpression)
        requested_attr = _resolve(match.group(1), names)
        if requested_attr != partition_key:
            raise NotImplementedError(
                "query on %r but index partition key is %r" % (requested_attr, partition_key)
            )
        wanted = values[match.group(2)]

        rows = []
        for item in self.items.values():
            if item.get(partition_key) != wanted:
                continue
            # A GSI is sparse: an item missing the index sort key is not in it.
            if IndexName and sort_key and sort_key not in item:
                continue
            rows.append(item)
        rows.sort(key=lambda row: str(row.get(sort_key, "")) if sort_key else "",
                  reverse=not ScanIndexForward)
        if Limit:
            rows = rows[:Limit]

        def shape(row):
            if projected is not None:
                # Only key attributes plus the INCLUDE list come back from the index.
                keep = set(projected) | {partition_key, self.partition_key}
                if sort_key:
                    keep.add(sort_key)
                if self.sort_key:
                    keep.add(self.sort_key)
                row = {key: value for key, value in row.items() if key in keep}
            return _project(row, ProjectionExpression, names)

        return {"Items": [shape(row) for row in rows], "Count": len(rows)}

    def batch_writer(self):
        return _FakeBatchWriter(self)


class _FakeBatchWriter:
    def __init__(self, table):
        self.table = table

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def put_item(self, Item):
        self.table.items[self.table._key_of(Item)] = copy.deepcopy(Item)


class FakeDynamoClient:
    """Low-level client: TransactWriteItems and BatchGetItem only."""

    def __init__(self, tables):
        self.tables = tables

    def transact_write_items(self, TransactItems):
        from common import aws

        staged = []
        reasons = []
        failed = False
        for entry in TransactItems:
            put = entry["Put"]
            table = self.tables[put["TableName"]]
            item = aws.deserialize(put["Item"])
            existing = table.items.get(table._key_of(item), {})
            if not _evaluate_condition(put.get("ConditionExpression"), existing, {}, {}):
                reasons.append({"Code": "ConditionalCheckFailed"})
                failed = True
            else:
                reasons.append({"Code": "None"})
                staged.append((table, item))
        if failed:
            raise TransactionCanceled(reasons)
        for table, item in staged:  # all-or-nothing, like the real service
            table.items[table._key_of(item)] = item
        return {}

    def batch_get_item(self, RequestItems):
        from common import aws

        responses = {}
        for table_name, spec in RequestItems.items():
            table = self.tables[table_name]
            rows = []
            for raw_key in spec["Keys"]:
                key = aws.deserialize(raw_key)
                item = table.items.get(table._key_from(key))
                if item:
                    projected = _project(item, spec.get("ProjectionExpression"), {})
                    rows.append(aws.serialize(projected))
            responses[table_name] = rows
        return {"Responses": responses}


class FakeSqs:
    def __init__(self):
        self.messages = []

    def send_message(self, QueueUrl, MessageBody, MessageAttributes=None):
        message_id = uuid.uuid4().hex
        self.messages.append(
            {"messageId": message_id, "body": MessageBody, "attributes": MessageAttributes or {}}
        )
        return {"MessageId": message_id}

    def as_event(self):
        """Render queued messages as a Lambda SQS event."""
        return {"Records": [{"messageId": m["messageId"], "body": m["body"]} for m in self.messages]}

    def payloads(self):
        return [json.loads(m["body"]) for m in self.messages]


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = {"Body": Body, "meta": kwargs}
        return {"ETag": "fake"}

    def generate_presigned_url(self, operation, Params=None, ExpiresIn=900):
        params = Params or {}
        return "https://%s.s3.amazonaws.com/%s?X-Amz-Expires=%d" % (
            params.get("Bucket"), params.get("Key"), ExpiresIn
        )


class FakeSns:
    def __init__(self):
        self.published = []

    def publish(self, TopicArn, Subject=None, Message=None):
        self.published.append({"topic": TopicArn, "subject": Subject, "message": Message})
        return {"MessageId": uuid.uuid4().hex}


class FakeSsm:
    def __init__(self, parameters=None):
        self.parameters = parameters or {}

    def get_parameter(self, Name, WithDecryption=False):
        if Name not in self.parameters:
            raise KeyError(Name)
        return {"Parameter": {"Name": Name, "Value": self.parameters[Name]}}


class FakeContext:
    def __init__(self, request_id=None):
        self.aws_request_id = request_id or uuid.uuid4().hex
        self.function_name = "test-function"
        self.memory_limit_in_mb = 256

    def get_remaining_time_in_millis(self):
        return 30000
