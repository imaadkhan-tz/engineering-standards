# Input, injection, deserialization and XML

Last verified: 2026-11-28. Assumes Python 3.12+ (3.14 changes noted), Pydantic 2.x, SQLAlchemy 2.x, .NET 10.

## Contents
- Schemas and size bounds
- SQL: values, identifiers, LIKE, raw SQL in ORMs
- Processes and argument injection
- Templates
- File paths, uploads and archives
- Deserialization
- XML
- Regular expressions on input
- Headers and logs

## Schemas and size bounds
The general mechanics are in `handling-errors` (`boundary-validation.md`). The security-specific checklist:
- Unknown fields rejected on inputs you own (`extra="forbid"`), so a field you didn't model can't reach the entity.
- Every string, list, map, number and file has a maximum. Include nested lists: `items: list[Item]` with 100 items
  each holding 100 tags is 10,000 objects.
- Request body limit at the server or proxy, below what the app can parse in memory.
- Decompressed size limit for gzip request bodies, uploads and archives, enforced while streaming, not after.
- IDs parsed into their real type (`UUID`, `int`) at the edge, so a path segment can't carry `../` or SQL.
- Enumerations closed (`Literal[...]`, C# enum with `Enum.IsDefined` or a validator); free text only where the domain needs it.

## SQL: values, identifiers, LIKE, raw SQL in ORMs
- **Values** are always bound parameters. ORMs do this for you until someone reaches for raw SQL:
  ```python
  s.execute(text("SELECT id FROM orders WHERE status = :s AND total > :t"), {"s": status, "t": minimum})
  ```
  ```csharp
  // FromSql / SqlQuery / ExecuteSql (EF Core 7+) turn interpolation holes into parameters.
  await db.Database.ExecuteSqlAsync($"UPDATE orders SET status = {status} WHERE id = {id}", ct);
  // FromSqlRaw / ExecuteSqlRaw with string interpolation are the injection path. CA2100/CA3001 flag them.
  ```
- **Identifiers** (sort column, table name, direction) can't be parameters. Map from an allow-list:
  ```python
  SORTABLE = {"created": Order.created_at, "total": Order.total}
  column = SORTABLE.get(sort_key) or raise_invalid("sort")
  stmt = select(Order).order_by(column.desc() if desc else column.asc())
  ```
- **LIKE patterns:** a bound parameter still interprets `%` and `_`. Escape them when the user means a literal
  substring, or a search for `%` scans everything: `Order.note.ilike(f"%{escape_like(q)}%", escape="\\")`.
- **Dynamic filters:** build them with the query builder (SQLAlchemy Core, LINQ), never by joining SQL strings.
- Python 3.14 template strings (`t"..."`) let a library see the interpolations separately and bind them. Use them only
  through a driver or library that supports them; formatting a t-string to `str` yourself discards the protection.

## Processes and argument injection
- Pass an argument list, never a shell string. No `shell=True`, `os.system`, `os.popen`, or `cmd /c` with input.
- An argument list stops shell injection but not argument injection: a filename of `--output=/etc/passwd` or a git ref
  of `--upload-pack=...` is read as an option. Put `--` before positional input, and validate input that must not start
  with `-`.
- Prefer a library over a subprocess (Pillow over `convert`, `pygit2` or the hosting API over `git`).
- Always set `timeout=` and `check=True`.
```csharp
var psi = new ProcessStartInfo("convert") { ArgumentList = { "--", inputPath, outputPath } };  // ArgumentList, not Arguments
```

## Templates
- Never compile a user-supplied string as a template (`Template(user_text)`, `env.from_string(user_text)`,
  Razor runtime compilation of input). That is server-side template injection, which is code execution in Jinja2.
- Render user data *into* fixed templates with autoescaping on: `jinja2.Environment(autoescape=select_autoescape())`.
  ruff `S701` flags autoescape off; `S704` flags `Markup(...)` on dynamic input.
- Emails and PDFs are HTML too: escape there as well.

## File paths, uploads and archives
- Never join input into a path and trust it. Resolve (which follows symlinks), then check containment, and when the
  caller names a file, refuse the base directory itself: `""` and `"."` resolve to it and pass `is_relative_to`.

<!-- snippet: sec-3-safe-path -->
```python
from pathlib import Path

class InvalidPath(ValueError): ...

def resolve_inside(base: Path, user_name: str) -> Path:
    root = base.resolve()
    target = (root / user_name).resolve()     # an absolute user_name replaces root entirely
    if target == root or not target.is_relative_to(root):
        raise InvalidPath(user_name)
    return target
```
- Better: store uploads under a generated key (UUID) and keep the original name only as metadata.
- Check upload type by content (magic bytes), not by the extension or `Content-Type` header; cap size while streaming.
- Archives: zip and tar entries can contain `../` paths, absolute paths and symlinks ("zip slip"). For tar, use
  `tarfile.extractall(path, filter="data")` (Python 3.12+; the default from 3.14). For zip, validate each member's
  resolved path and cap total uncompressed size and entry count.
- Serve user files from a separate domain or with `Content-Disposition: attachment` so they can't run as your origin.

## Deserialization
Formats that can instantiate arbitrary types execute code chosen by whoever wrote the bytes. "Untrusted" includes
anything another party can write: uploads, caches, queues, buckets, a database column populated from a request.

| Unsafe on untrusted data | Use instead | Lint |
|---|---|---|
| `pickle`, `shelve`, `marshal`, `dill`, `jsonpickle`, `joblib.load` | JSON plus a Pydantic model; `msgpack` for compact data | ruff `S301` |
| `yaml.load` with `Loader`/`UnsafeLoader`/`FullLoader` | `yaml.safe_load` | ruff `S506` |
| `torch.load` on downloaded checkpoints with `weights_only=False` | `weights_only=True` (the default since PyTorch 2.6); safetensors | review |
| .NET `BinaryFormatter`, `SoapFormatter`, `NetDataContractSerializer`, `LosFormatter` | `System.Text.Json` with concrete types | `CA2300` and related |
| Newtonsoft `TypeNameHandling` other than `None` | `TypeNameHandling.None`; System.Text.Json `[JsonDerivedType]` allow-lists for polymorphism | `CA2326`, `CA2327`, `CA2328` |

`BinaryFormatter` throws on use from .NET 9 onward, and the switches that re-enabled it are gone. Code that still
references it is migration debt, not a working feature.

If you must accept a signed blob (a cache entry, a session cookie), verify an HMAC before deserializing, and still use a
data-only format.

## XML
XML parsers can expand entities exponentially (billion laughs), fetch external entities (XXE: local file read, SSRF)
and decompress bombs.
- **Python:** parse untrusted XML with `defusedxml` (`defusedxml.ElementTree.fromstring`), which rejects DTDs and entity
  tricks regardless of parser or Expat version. The standard library's own guidance depends on the bundled Expat
  version (2.7.2 or later for the entity-expansion fixes), which you don't control across environments. With lxml,
  construct the parser explicitly: `etree.XMLParser(resolve_entities=False, no_network=True, dtd_validation=False, load_dtd=False)`.
- **.NET:** `XmlReader.Create(stream, new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null })`.
  Don't load untrusted XML through `XmlDocument.Load` with a resolver, `DataSet.ReadXml` or `DataTable.ReadXml`.
  Analyzers: `CA3075`, `CA5369`, `CA2350`, `CA2351`.
- Prefer JSON for new interfaces. Accept XML only where a standard requires it (SAML, some government and banking feeds).

## Regular expressions on input
Backtracking regexes on attacker-controlled strings can take exponential time (ReDoS). In Python, keep patterns linear
(no nested quantifiers like `(a+)+`), bound input length before matching, or use the `re2` binding for user-supplied
patterns. In .NET, pass a `matchTimeout`, or use `RegexOptions.NonBacktracking` (.NET 7+) for untrusted input.

## Headers and logs
- Reject CR and LF in values that go into response headers (redirect targets, filenames in `Content-Disposition`).
- Structured logging (JSON) prevents log forging by newline injection; free-text log lines built from input don't.
- Open redirects: redirect only to relative paths or an allow-listed set of hosts.

## Sources
- OWASP Input Validation Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
- OWASP Query Parameterization Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Query_Parameterization_Cheat_Sheet.html
- OWASP OS Command Injection Defense Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/OS_Command_Injection_Defense_Cheat_Sheet.html
- OWASP Deserialization Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Deserialization_Cheat_Sheet.html
- OWASP XML External Entity Prevention Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/XML_External_Entity_Prevention_Cheat_Sheet.html
- OWASP File Upload Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
- Python docs, "XML security": https://docs.python.org/3/library/xml.html#xml-security ; `tarfile` extraction filters: https://docs.python.org/3/library/tarfile.html#tarfile-extraction-filter
- defusedxml: https://github.com/tiran/defusedxml
- Microsoft, "BinaryFormatter security guide": https://learn.microsoft.com/dotnet/standard/serialization/binaryformatter-security-guide
- .NET security analyzer rules: https://learn.microsoft.com/dotnet/fundamentals/code-analysis/quality-rules/security-warnings
- EF Core, "SQL Queries": https://learn.microsoft.com/ef/core/querying/sql-queries
