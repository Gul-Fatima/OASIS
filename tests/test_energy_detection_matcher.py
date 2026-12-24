import pytest

from modules.energy_detection.matcher import (
    IMPLEMENTED_RULE_IDS,
    audit_rule_coverage,
    identify_issues,
)
from modules.energy_detection.opportunities import collect_issues
from modules.energy_detection.selftest import RULE_CASES, run_selftest


@pytest.mark.parametrize(
    ("language", "source", "expected_rules"),
    [
        (
            "cpp",
            """\
void scan(std::vector<int>& items) {
    if (items.size() == 0) { return; }
    for (int i = 0; i < items.size(); ++i) { use(items[i]); }
    std::vector<int> result;
    for (auto item : items) { result.push_back(item * item); }
    std::string text = "";
    for (auto item : items) { text += "x"; }
}
""",
            {"C3.S1.R1", "C3.S1.R2", "C4.S8.R1", "C10.S4.R1"},
        ),
        (
            "javascript",
            """\
function scan(items) {
    for (let i = 0; i < items.length; i++) { use(items[i]); }
    const result = [];
    for (const item of items) { result.push(item * item); }
    let text = "";
    for (const item of items) { text += "x"; }
}
""",
            {"C3.S1.R1", "C3.S1.R2", "C10.S4.R1"},
        ),
    ],
)
def test_ast_grep_rules_match_cpp_and_javascript(language, source, expected_rules):
    report = identify_issues(source, f"sample.{language}", language)

    assert {issue["rule_id"] for issue in report["issues"]} == expected_rules
    assert report["summary"]["matcher_failures"] == []
    for issue in report["issues"]:
        assert issue["kb_rule_found"] is True
        assert issue["strategy"]
        if language == "cpp":
            assert issue["location"]["function"] == "scan"
        assert {
            "rule_id",
            "category_id",
            "category_name",
            "subcategory_id",
            "subcategory_name",
            "pattern",
            "location",
            "capture",
            "rewrite_hint",
            "guards",
            "guard_status",
            "confidence",
            "evidence_strength",
            "evidence",
            "strategy",
            "preconditions",
            "expected_benefit",
            "fix_mode",
            "kb_rule_found",
        } <= issue.keys()

    integrated = collect_issues(source, f"sample.{language}", language)
    assert {
        issue["rule_id"]
        for issue in integrated
        if issue["origin"] == "structural"
    } == expected_rules


def test_existing_python_rule_examples_still_pass():
    report = run_selftest()

    assert report["failed_count"] == 0
    assert report["passed_count"] == report["case_count"]
    for case in RULE_CASES:
        result = identify_issues(case.source, f"<case: {case.name}>")
        assert result["summary"]["matcher_failures"] == []


@pytest.mark.parametrize(
    ("language", "positive", "negative", "rule_id"),
    [
        ("python", "if False:\n    work()\n", "if flag:\n    work()\n", "C1.S3.R1"),
        ("python", "if True:\n    work()\n", "if flag:\n    work()\n", "C1.S3.R1"),
        ("cpp", "void f() { if (false) { work(); } }", "void f(bool x) { if (x) { work(); } }", "C1.S3.R1"),
        ("cpp", "void f() { if (true) { work(); } }", "void f(bool x) { if (x) { work(); } }", "C1.S3.R1"),
        ("javascript", "function f() { if (false) { work(); } }", "function f(x) { if (x) { work(); } }", "C1.S3.R1"),
        ("javascript", "function f() { if (true) { work(); } }", "function f(x) { if (x) { work(); } }", "C1.S3.R1"),
        ("python", "1 + 2\n", "make_value() + 2\n", "C1.S5.R1"),
        ("cpp", "void f() { 1 + 2; }", "void f() { make_value() + 2; }", "C1.S5.R1"),
        ("javascript", "function f() { 1 + 2; }", "function f() { makeValue() + 2; }", "C1.S5.R1"),
        ("cpp", 'void f() { for (int i = 0; i < 3; ++i) { std::regex re("abc"); } }', 'void f() { for (int i = 0; i < 3; ++i) { std::regex re(pattern); } }', "C3.S3.R1"),
        ("javascript", 'function f() { for (let i = 0; i < 3; i++) { const re = new RegExp("abc"); } }', "function f(pattern) { for (let i = 0; i < 3; i++) { const re = new RegExp(pattern); } }", "C3.S3.R1"),
        ("python", "for item in items:\n    items.remove(item)\n", "for item in items:\n    print(item)\n", "C3.S7.R1"),
        ("python", "if left < middle and middle < right:\n    work()\n", "if left < middle and other < right:\n    work()\n", "C4.S8.R2"),
        ("python", "if left >= middle and middle >= right:\n    work()\n", "if left >= middle and other >= right:\n    work()\n", "C4.S8.R2"),
        ("python", 'contents = open(path).read()\n', "for line in open(path):\n    work(line)\n", "C6.S3.R3"),
        ("python", 'contents = open(path).readlines()\n', "for line in open(path):\n    work(line)\n", "C6.S3.R3"),
        ("javascript", 'const contents = fs.readFileSync(path);\n', "const stream = fs.createReadStream(path);\n", "C6.S3.R3"),
        ("python", "def collect(items=[]):\n    items.append(1)\n", "def collect(items=[]):\n    return len(items)\n", "C6.S7.R1"),
        ("python", "def collect(items={}):\n    items.update({1: 2})\n", "def collect(items={}):\n    return len(items)\n", "C6.S7.R1"),
        ("python", "def collect(items=set()):\n    items.add(1)\n", "def collect(items=set()):\n    return len(items)\n", "C6.S7.R1"),
        ("python", "async def fetch(url):\n    requests.get(url)\n", "def fetch(url):\n    requests.get(url)\n", "C11.S4.R1"),
        ("python", "async def fetch(url):\n    urllib.request.urlopen(url)\n", "def fetch(url):\n    urllib.request.urlopen(url)\n", "C11.S4.R1"),
        ("javascript", 'async function load(path) { fs.readFileSync(path); }', 'function load(path) { fs.readFileSync(path); }', "C11.S4.R1"),
        ("javascript", 'async function run(command) { child_process.execSync(command); }', 'function run(command) { child_process.execSync(command); }', "C11.S4.R1"),
        ("python", "def f():\n    return\n    work()\n", "def f():\n    return\n", "C1.S1.R1"),
        ("cpp", "int f() { return 1; work(); }", "int f() { return 1; }", "C1.S1.R1"),
        ("javascript", "function f() { return 1; work(); }", "function f() { return 1; }", "C1.S1.R1"),
        ("python", "if first:\n    work()\nelif second:\n    work()\n", "if first:\n    work()\nelif second:\n    other()\n", "C1.S3.R2"),
        ("python", '"value".lower()\n', 'result = "value".lower()\n', "C1.S5.R3"),
        ("javascript", '"value".toLowerCase();', 'const result = "value".toLowerCase();', "C1.S5.R3"),
        ("python", "for item in items:\n    temporary = []\n", "temporary = []\nfor item in items:\n    use(temporary)\n", "C3.S3.R2"),
        ("python", "for item in items:\n    def helper():\n        return item\n", "def helper():\n    return 1\n", "C3.S3.R3"),
        ("python", "for path in paths:\n    with open(path) as handle:\n        consume(handle)\n", "with open(path) as handle:\n    consume(handle)\n", "C3.S3.R4"),
        ("python", "value = min(sorted(values))\n", "value = min(values)\n", "C3.S6.R2"),
        ("python", "if 0.1 == value:\n    work()\n", "if 1 == value:\n    work()\n", "C4.S8.R3"),
        ("cpp", "void f(double value) { if (0.1 == value) { work(); } }", "void f(int value) { if (1 == value) { work(); } }", "C4.S8.R3"),
        ("javascript", "if (0.1 == value) { work(); }", "if (1 == value) { work(); }", "C4.S8.R3"),
        ("python", "result = sum(list(values))\n", "result = sum(values)\n", "C6.S3.R2"),
        ("python", "def load(value):\n    return fetch(value)\n", "def load(value):\n    log(value)\n    return fetch(value)\n", "C2.S1.R1"),
        ("python", "def load():\n    return fetch()\n", "def load():\n    log()\n    return fetch()\n", "C2.S1.R1"),
        ("cpp", "int load(int value) { return fetch(value); }", "int load(int value) { log(value); return fetch(value); }", "C2.S1.R1"),
        ("javascript", "function load(value) { return fetch(value); }", "function load(value) { log(value); return fetch(value); }", "C2.S1.R1"),
        ("python", "value = 1\nvalue = 2\nprint(value)\n", "value = 1\nprint(value)\nvalue = 2\n", "C1.S2.R1"),
        ("python", "while ready:\n    if ready:\n        work()\n", "while ready:\n    if done:\n        work()\n", "C1.S3.R3"),
        ("python", "[1, 2, 3]\n", "values = [1, 2, 3]\n", "C1.S5.R2"),
        ("javascript", "[1, 2, 3];", "const values = [1, 2, 3];", "C1.S5.R2"),
        ("python", "for item in items:\n    mode = os.getenv('MODE')\n", "mode = os.getenv('MODE')\nfor item in items:\n    use(mode)\n", "C3.S2.R3"),
        ("cpp", 'void f(std::vector<int>& items) { for (int x : items) { auto mode = std::getenv("MODE"); } }', 'void f(std::vector<int>& items) { auto mode = std::getenv("MODE"); for (int x : items) { use(mode); } }', "C3.S2.R3"),
        ("javascript", 'for (const item of items) { const mode = process.env.MODE; }', 'const mode = process.env.MODE; for (const item of items) { use(mode); }', "C3.S2.R3"),
        ("python", "result = list(values)[:3]\n", "result = list(values)\n", "C3.S6.R1"),
        ("javascript", "const first = Array.from(values).slice(0, 3);", "const all = Array.from(values);", "C3.S6.R1"),
        ("python", "top = sorted(values)[:3]\n", "top = sorted(values)\n", "C3.S6.R4"),
        ("python", "while index < len(items):\n    use(items[index])\n    index += 1\n", "while index < len(items):\n    items.append(index)\n    index += 1\n", "C3.S2.R1"),
        ("python", "for item in items:\n    if item == target:\n        result = item\n", "for item in items:\n    if item == target:\n        result = item\n        break\n", "C3.S5.R1"),
        ("python", "allowed = [1, 2, 3, 4]\nfor row in rows:\n    for value in row:\n        if value in allowed:\n            use(value)\n", "allowed = {1, 2, 3, 4}\nfor row in rows:\n    for value in row:\n        if value in allowed:\n            use(value)\n", "C3.S4.R1"),
        ("python", "items = [1, 2, 3, 4]\nfor left in range(len(items)):\n    for right in range(len(items)):\n        if items[left] == items[right]:\n            use(left, right)\n", "items = [1, 2, 3, 4]\nfor left in range(len(items)):\n    for right in range(len(items)):\n        if items[left] < items[right]:\n            use(left, right)\n", "C3.S4.R3"),
        ("python", "selected = list(filter(valid, cursor.fetchall()))\n", "selected = list(filter(valid, rows))\n", "C3.S6.R3"),
        ("python", "if (left is None) & (right is None):\n    work()\n", "if (left is None) and (right is None):\n    work()\n", "C4.S1.R2"),
        ("python", "if ready:\n    first()\nelif ready:\n    second()\n", "if ready:\n    first()\nelif done:\n    second()\n", "C4.S2.R3"),
        ("python", "if first:\n    if second:\n        if third:\n            work()\n", "if first:\n    if second:\n        work()\n", "C4.S3.R1"),
        ("cpp", "void f(bool a, bool b, bool c) { if (a) { if (b) { if (c) { work(); } } } }", "void f(bool a, bool b) { if (a) { if (b) { work(); } } }", "C4.S3.R1"),
        ("javascript", "function f(a, b, c) { if (a) { if (b) { if (c) { work(); } } } }", "function f(a, b) { if (a) { if (b) { work(); } } }", "C4.S3.R1"),
        ("python", 'if kind == "a":\n    first()\nelif kind == "b":\n    second()\n', 'if kind == "a":\n    first()\nelif kind == "a":\n    second()\n', "C4.S4.R2"),
        ("python", "for item in list(items):\n    use(item)\n", "for item in items:\n    use(item)\n", "C6.S2.R1"),
        ("python", "result = list(list(items))\n", "result = list(items)\n", "C6.S2.R2"),
        ("python", "for item in items:\n    buffer = bytearray()\n", "buffer = bytearray()\nfor item in items:\n    use(buffer)\n", "C6.S5.R3"),
        ("javascript", "for (const item of items) { const buffer = Buffer.alloc(1024); }", "const buffer = Buffer.alloc(1024); for (const item of items) { use(buffer); }", "C6.S5.R3"),
        ("javascript", "for (const item of items) { const buffer = Buffer.allocUnsafe(1024); }", "const buffer = Buffer.allocUnsafe(1024); for (const item of items) { use(buffer); }", "C6.S5.R3"),
        ("python", "for path in paths:\n    handle = open(path)\n    use(handle)\n", "for path in paths:\n    handle = open(path)\n    handle.close()\n", "C6.S6.R3"),
        ("python", "cache = []\ndef add(item):\n    global cache\n    cache.append(item)\n", "cache = []\ndef read():\n    global cache\n    return cache\n", "C6.S7.R2"),
        ("python", "largest = sorted(values)[-1]\n", "largest = max(values)\n", "C7.S2.R3"),
        ("python", "smallest = sorted(values)[0]\n", "smallest = min(values)\n", "C7.S2.R3"),
        ("python", "selected = list(filter(valid, sorted(values)))\n", "selected = sorted(filter(valid, values))\n", "C7.S4.R1"),
        ("python", "def parse(text):\n    result = json.loads(text)\n    if not text:\n        return None\n    return result\n", "def parse(text):\n    if not text:\n        return None\n    result = json.loads(text)\n    return result\n", "C7.S4.R3"),
        ("python", 'for item in items:\n    cursor.execute("INSERT INTO t(v) VALUES (?)", (item,))\n', 'for item in items:\n    cursor.execute("UPDATE t SET v = ?", (item,))\n', "C9.S1.R1"),
        ("python", "for chunk in chunks:\n    file.write(chunk)\n", "file.write(data)\nfor chunk in chunks:\n    use(chunk)\n", "C9.S1.R2"),
        ("python", "rows = cursor.fetchall()[:10]\n", "rows = cursor.fetchmany(10)\n", "C9.S2.R2"),
        ("python", 'for item in items:\n    result = cursor.execute("SELECT name FROM t WHERE id = ?", (item,)).fetchone()\n', 'for item in items:\n    result = cursor.execute("UPDATE t SET id = ?", (item,)).fetchone()\n', "C9.S3.R1"),
        ("python", 'cursor.execute("SELECT * FROM users, orders")\n', 'cursor.execute("SELECT * FROM users JOIN orders ON users.id = orders.user_id")\n', "C9.S4.R1"),
        ("python", "for column in range(columns):\n    for row in range(rows):\n        value = matrix[row][column]\n", "for row in range(rows):\n    for column in range(columns):\n        value = matrix[row][column]\n", "C12.S1.R1"),
        ("python", 'if kind == "a":\n    first()\nif kind == "b":\n    second()\n', 'if kind == "a":\n    first()\nif kind == "a":\n    second()\n', "C4.S4.R1"),
        ("python", "if isinstance(value, A):\n    a()\nelif isinstance(value, B):\n    b()\nelif isinstance(value, C):\n    c()\n", "if isinstance(value, A):\n    a()\nelif isinstance(value, B):\n    b()\n", "C4.S5.R2"),
        ("javascript", "if (value instanceof A) { a(); } else if (value instanceof B) { b(); } else if (value instanceof C) { c(); }", "if (value instanceof A) { a(); } else if (value instanceof B) { b(); }", "C4.S5.R2"),
        ("python", "total = value + value\n", "total = value + other\n", "C1.S4.R1"),
        ("cpp", "int total = value + value;", "int total = value + other;", "C1.S4.R1"),
        ("javascript", "const total = value + value;", "const total = value + other;", "C1.S4.R1"),
        ("python", "def combine(left, right):\n    result = left + right\n    return result\n", "def combine(left, right):\n    result = left\n    return result\n", "C1.S7.R1"),
        ("python", "def combine(left, right):\n    result = left + right\n    return result\n", "def combine(left, right):\n    result = left + right\n    log(result)\n    return result\n", "C1.S7.R1"),
        ("python", "for row in rows:\n    ordered = sorted(config)\n", "ordered = sorted(config)\n", "C3.S2.R2"),
        ("python", "for row in rows:\n    ordered = sorted(config)\n", "for row in rows:\n    config.append(row)\n    ordered = sorted(config)\n", "C3.S2.R2"),
        ("python", "for left in items:\n    first(left)\nfor right in items:\n    second(right)\n", "for left in items:\n    first(left)\nfor right in other:\n    second(right)\n", "C3.S2.R4"),
        ("cpp", "void f() { for (auto left : items) { first(left); } for (auto right : items) { second(right); } }", "void f() { for (auto left : items) { first(left); } for (auto right : other) { second(right); } }", "C3.S2.R4"),
        ("javascript", "function f() { for (const left of items) { first(left); } for (const right of items) { second(right); } }", "function f() { for (const left of items) { first(left); } for (const right of other) { second(right); } }", "C3.S2.R4"),
        ("python", "def f(flag):\n    if flag:\n        return 1\n    else:\n        return 1\n", "def f(flag):\n    if flag:\n        return 1\n    else:\n        return 2\n", "C1.S1.R3"),
        ("cpp", "int f(bool flag) { if (flag) { return 1; } else { return 1; } }", "int f(bool flag) { if (flag) { return 1; } else { return 2; } }", "C1.S1.R3"),
        ("javascript", "function f(flag) { if (flag) { return 1; } else { return 1; } }", "function f(flag) { if (flag) { return 1; } else { return 2; } }", "C1.S1.R3"),
        ("python", "if flag:\n    return 1\nelse:\n    return 1\n", "if check():\n    return 1\nelse:\n    return 1\n", "C1.S1.R3"),
        ("python", "value = 0\nwork()\nvalue = 2\n", "value = 0\nprint(value)\nvalue = 2\n", "C1.S6.R1"),
        ("python", "class Service:\n    def normalize(self, value):\n        return abs(value)\n", "class Service:\n    def normalize(self, value):\n        return self.factor * value\n", "C2.S2.R1"),
        ("python", "for record in records:\n    for candidate in candidates:\n        if candidate.id == record.id:\n            break\n", "for record in records:\n    for candidate in candidates:\n        if candidate.id == record.name:\n            break\n", "C3.S4.R2"),
        ("cpp", "void f() { for (auto record : records) { for (auto candidate : candidates) { if (candidate.id == record.id) { break; } } } }", "void f() { for (auto record : records) { for (auto candidate : candidates) { if (candidate.id == record.name) { break; } } } }", "C3.S4.R2"),
        ("javascript", "for (const record of records) { for (const candidate of candidates) { if (candidate.id === record.id) { break; } } }", "for (const record of records) { for (const candidate of candidates) { if (candidate.id === record.name) { break; } } }", "C3.S4.R2"),
        ("python", "for record in records:\n    for candidate in candidates:\n        if candidate.id == record.id:\n            process(record, candidate)\n", "for record in records:\n    for candidate in candidates:\n        if candidate.id == record.name:\n            process(record, candidate)\n", "C3.S4.R4"),
        ("cpp", "void f() { for (auto record : records) { for (auto candidate : candidates) { if (candidate.id == record.id) { process(record, candidate); } } } }", "void f() { for (auto record : records) { for (auto candidate : candidates) { if (candidate.id == record.name) { process(record, candidate); } } } }", "C3.S4.R4"),
        ("javascript", "for (const record of records) { for (const candidate of candidates) { if (candidate.id === record.id) { process(record, candidate); } } }", "for (const record of records) { for (const candidate of candidates) { if (candidate.id === record.name) { process(record, candidate); } } }", "C3.S4.R4"),
        ("python", "result = sum([item * 2 for item in values])\n", "result = sum([1, 2, 3])\n", "C5.S4.R1"),
        ("python", "result = any([item for item in values])\n", "result = any([True, False])\n", "C5.S4.R1"),
        ("python", "result = all([item for item in values])\n", "result = all([True, False])\n", "C5.S4.R1"),
        ("python", "result = min([item for item in values])\n", "result = min([1, 2, 3])\n", "C5.S4.R1"),
        ("python", "result = max([item for item in values])\n", "result = max([1, 2, 3])\n", "C5.S4.R1"),
        ("python", "def load(path):\n    handle = open(path)\n    data = handle.read()\n    return data\n", "def load(path):\n    with open(path) as handle:\n        return handle.read()\n", "C6.S6.R1"),
        ("python", "def load(path):\n    handle = open(path)\n    data = handle.read()\n    return data\n", "def load(path):\n    handle = open(path)\n    data = handle.read()\n    handle.close()\n    return data\n", "C6.S6.R1"),
        ("python", "def total(items):\n    if not items:\n        return 0\n    return items[0] + total(items[1:])\n", "def total(items):\n    return items[0] + total(items[1:])\n", "C7.S3.R1"),
        ("python", "def total(items):\n    if not items:\n        return 0\n    return items[0] + total(items[1:])\n", "def total(items):\n    if not items:\n        return 0\n    return items[0] + process(items[1:])\n", "C7.S3.R1"),
        ("python", "class Point:\n    def __init__(self, x, y):\n        self.x = x\n        self.y = y\n", "class Point:\n    def __init__(self, x, y):\n        self.x = x\n        self.y = y\n    def distance(self):\n        return 0\n", "C6.S1.R3"),
        ("python", "def fib(n):\n    if n <= 1:\n        return n\n    return fib(n - 1) + fib(n - 2)\n", "def fib(n):\n    if n <= 1:\n        return n\n    return fib(n - 1) + fib(n - 1)\n", "C7.S3.R3"),
        ("python", "for item in values:\n    result.insert(0, item)\n", "for item in values:\n    result.append(item)\n", "C3.S7.R3"),
        ("python", "while values:\n    item = values.pop(0)\n", "while values:\n    item = values.pop()\n", "C3.S7.R3"),
        ("cpp", "void f() { for (auto item : values) { result.insert(result.begin(), item); } }", "void f() { for (auto item : values) { result.push_back(item); } }", "C3.S7.R3"),
        ("cpp", "void f() { while (!values.empty()) { values.erase(values.begin()); } }", "void f() { while (!values.empty()) { values.pop_back(); } }", "C3.S7.R3"),
        ("javascript", "for (const item of values) { result.unshift(item); }", "for (const item of values) { result.push(item); }", "C3.S7.R3"),
        ("javascript", "while (values.length) { values.shift(); }", "while (values.length) { values.pop(); }", "C3.S7.R3"),
        ("python", "for item in items:\n    if isinstance(item, Widget):\n        first(item)\n    if isinstance(item, Widget):\n        second(item)\n", "for item in items:\n    if isinstance(item, Widget):\n        first(item)\n    if isinstance(item, Gadget):\n        second(item)\n", "C4.S5.R1"),
        ("javascript", "for (const item of items) { if (item instanceof Widget) { first(item); } if (item instanceof Widget) { second(item); } }", "for (const item of items) { if (item instanceof Widget) { first(item); } if (item instanceof Gadget) { second(item); } }", "C4.S5.R1"),
        ("python", "total = 0\nfor value in values:\n    total += value\n", "total = 1\nfor value in values:\n    total += value\n", "C10.S1.R1"),
        ("python", "if ready and ready:\n    work()\n", "if ready and done:\n    work()\n", "C4.S2.R2"),
        ("cpp", "void f(bool ready) { if (ready && ready) { work(); } }", "void f(bool ready, bool done) { if (ready && done) { work(); } }", "C4.S2.R2"),
        ("javascript", "if (ready && ready) { work(); }", "if (ready && done) { work(); }", "C4.S2.R2"),
        ("python", "value = first if ready else second if done else fallback\n", "value = first if ready else fallback\n", "C4.S3.R3"),
    ],
)
def test_added_rules_have_narrow_positive_and_negative_examples(
    language, positive, negative, rule_id
):
    positive_report = identify_issues(positive, f"positive.{language}", language)
    negative_report = identify_issues(negative, f"negative.{language}", language)

    assert rule_id in {issue["rule_id"] for issue in positive_report["issues"]}
    assert rule_id not in {issue["rule_id"] for issue in negative_report["issues"]}
    assert positive_report["summary"]["matcher_failures"] == []
    assert negative_report["summary"]["matcher_failures"] == []


def test_keyed_nested_search_and_join_rules_are_distinct():
    search_source = (
        "for record in records:\n"
        "    for candidate in candidates:\n"
        "        if candidate.id == record.id:\n"
        "            break\n"
    )
    join_source = (
        "for record in records:\n"
        "    for candidate in candidates:\n"
        "        if candidate.id == record.id:\n"
        "            process(record, candidate)\n"
    )

    search_rules = {
        issue["rule_id"]
        for issue in identify_issues(search_source, "search.py", "python")["issues"]
    }
    join_rules = {
        issue["rule_id"]
        for issue in identify_issues(join_source, "join.py", "python")["issues"]
    }

    assert "C3.S4.R2" in search_rules
    assert "C3.S4.R4" not in search_rules
    assert "C3.S4.R4" in join_rules
    assert "C3.S4.R2" not in join_rules


def test_rule_audit_reports_every_okeb_id_without_claiming_unconfigured_rules():
    audit = audit_rule_coverage()
    rule_statuses = {rule["rule_id"]: rule["status"] for rule in audit["rules"]}

    assert audit["rule_count"] == 160
    assert audit["implemented_count"] == len(IMPLEMENTED_RULE_IDS)
    assert len(rule_statuses) == 160
    assert rule_statuses["C1.S3.R1"] == "implemented"
    assert rule_statuses["C1.S4.R2"] == "alias"
    assert rule_statuses["C12.S1.R1"] == "implemented"
    assert sum(audit["status_counts"].values()) == 160
