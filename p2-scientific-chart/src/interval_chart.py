"""Plot independent group means with explicitly named SD or SE from CSV/TSV."""
import argparse
import csv
import hashlib
import json
import math
import statistics
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

from figure_exports import export
from chart_series import series_key, category_runs, audit_series, check_pdf_series


MISSING = {"", "na", "n/a", "nan", "nr", "not reported", "缺报", "未报告", "—"}


def unit_factor(unit):
    """Return a dimension and a factor, without case folding SI prefixes."""
    unit=unicodedata.normalize("NFKC",unit).strip().replace("μ","u")
    if unit in ("min","h","hr"):
        return "s", 60 if unit=="min" else 3600
    if unit in ("°C","°F","K"):
        return unit,1
    if unit.count("/")==1:
        a,b=map(unit_factor,unit.split("/"))
        if a and b and a[0] in ("g","mol","m","L") and b[0] in ("L","s","g"):
            return a[0]+"/"+b[0],a[1]/b[1]
        return None
    m=re.fullmatch(r"(p|n|u|m|c|d|k|M|G)?(mol|Hz|Pa|Wh|W|V|A|s|m|g|L|J|N|Ω)",unit)
    if not m:return None
    prefix={None:1,"p":1e-12,"n":1e-9,"u":1e-6,"m":1e-3,"c":1e-2,"d":1e-1,"k":1e3,"M":1e6,"G":1e9}
    return m[2],prefix[m[1]]


def validate_conversion(args):
    """Reconstruct common scale factors independently of the plotting plan."""
    source=args.source_unit or args.unit
    target=args.unit
    start,finish=unit_factor(source),unit_factor(target)
    for field in (args.value,args.error_column,args.lower_column,args.upper_column):
        suffix=re.search(r"(?:\(([^()]+)\)|\[([^\[\]]+)\])\s*$",unicodedata.normalize("NFKC",field or ""))
        if not suffix or not start:continue
        stated=unit_factor(suffix[1] or suffix[2])
        if stated and (stated[0]!=start[0] or not math.isclose(stated[1],start[1],rel_tol=1e-10)):
            raise ValueError(f"列 {field!r} 的单位与原始单位 {source} 不符。先核对表头和换算方向。")
    info={"source":source,"target":target,"scale":args.scale}
    if not start or not finish:
        return dict(info,verification="no_conversion" if source==target and args.scale==1 else "manual_review")
    if start[0]!=finish[0]:
        raise ValueError(f"{source} → {target} 不能用此单一倍率换算。请核对量纲或先处理带偏移量的单位。")
    expected=start[1]/finish[1]
    if not math.isclose(args.scale,expected,rel_tol=1e-9,abs_tol=0):
        raise ValueError(f"{source} → {target} 应乘 {expected:.12g}，收到 {args.scale:.12g}。请核对单位和倍率。")
    return dict(info,verification="checked",expected_scale=expected)


def verify_error_column(args):
    """Reject explicit uncertainty mismatches without guessing opaque column names."""
    if args.mode != "summary":
        return
    columns = [k for k in [args.group, args.value, args.series, args.error_column,
                            args.n_column, args.lower_column, args.upper_column] if k]
    if len(set(columns)) != len(columns):
        raise ValueError("distinct source columns are required for the group, series, mean, n and uncertainty")
    if not args.error_column:
        return
    name = unicodedata.normalize("NFKC", args.error_column).strip().casefold()
    terms = {
        "SD": {"sd", "std", "stdev", "stddev", "standarddeviation", "标准差", "样本标准差"},
        "SE": {"se", "sem", "stderr", "standarderror", "standarderrorofthemean",
               "standarderrorofmean", "标准误", "标准误差", "均值标准误", "均值标准误差"},
    }
    # Accept a trailing parenthesized unit, e.g. “SEM (μg/L)”.
    unitless = re.sub(r"\s*(?:\([^()]*\)|\[[^\[\]]*\])$", "", name)
    forms = {re.sub(r"[\s_.-]", "", s) for s in [name, unitless]}
    for kind, words in terms.items():
        if forms.intersection(words) and kind != args.error_kind:
            raise ValueError(f"误差列 {args.error_column!r} 表示 {kind}，与工单 {args.error_kind} 冲突。请核对原表，不能直接改写误差定义。")


def number(cell):
    if cell is None:
        return None
    cell = str(cell).strip()
    if cell.lower() in MISSING:
        return None
    value = float(cell)
    if not math.isfinite(value):
        raise ValueError(f"non-finite data value: {cell}")
    return value


def sample_count(cell, locator, *, allow_zero=False):
    """Counts must remain exact even when two integers map to the same float."""
    if cell is None or str(cell).strip().lower() in MISSING:
        return None
    try:
        value = Decimal(str(cell).strip())
    except InvalidOperation as exc:
        raise ValueError(f"invalid sample count at {locator}: {cell}") from exc
    if (not value.is_finite() or value < (0 if allow_zero else 1)
            or value != value.to_integral_value() or value.adjusted() > 308):
        raise ValueError(f"invalid sample count at {locator}: {cell}")
    return int(value)


def source_rows(args, workbook=None):
    requested = [key for key in (args.error_column, args.n_column, args.lower_column, args.upper_column) if key]
    if getattr(args, "weight", None):
        requested.append(args.weight)
    if args.source.suffix.lower() == ".json":
        # Preserve the original decimal token until each column is interpreted.
        exact_counts = args.n_column or getattr(args, "weight_kind", None) == "frequency"
        data = json.loads(args.source.read_text(encoding="utf-8-sig"), parse_float=str if exact_counts else float)
        prefix = ""
        if args.records_key is not None:
            data = data[args.records_key]
            prefix = "/" + args.records_key.replace("~","~0").replace("/","~1")
        if not isinstance(data, list):
            raise ValueError("select the JSON array of records using --records-key")
        for idx, record in enumerate(data):
            if not isinstance(record, dict) or args.group not in record or args.value not in record:
                raise ValueError(f"unknown group or value at {prefix}/{idx}")
            if any(key not in record for key in requested):
                raise ValueError(f"missing requested summary field at {prefix}/{idx}")
            values = record[args.value]
            pointer = prefix + f"/{idx}/" + args.value.replace("~","~0").replace("/","~1")
            if isinstance(values, list):
                if args.mode != "raw" or not values:
                    raise ValueError(f"expected independent observations at {pointer}")
                for j, value in enumerate(values):
                    yield pointer + f"/{j}", dict(record, **{args.value:value})
            else:
                yield pointer, record
        return
    if args.source.suffix.lower()==".xlsx":
        try:
            from openpyxl import load_workbook
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            raise ValueError("XLSX 需要 openpyxl。") from exc
        book=load_workbook(args.source,read_only=True,data_only=False)
        try:
            sheet=getattr(args,"sheet",None)
            if not sheet and len(book.worksheets)!=1:
                raise ValueError("Multiple worksheets. Select --sheet explicitly.")
            if sheet and sheet not in book.sheetnames:
                raise ValueError(f"Unknown worksheet: {sheet}")
            tab=book[sheet] if sheet else book.worksheets[0]
            header_row = getattr(args, "header_row", None) or 1
            rows=tab.iter_rows(min_row=header_row)
            head=[str(c.value).strip() if c.value is not None else "" for c in next(rows,())]
            needed = {args.group,args.value,*requested}
            needed.update(k for k in (args.series,args.subject,args.where[0] if args.where else None) if k)
            ambiguous = sorted(k for k in needed if not k or head.count(k) != 1)
            if ambiguous:
                raise ValueError(f"{tab.title}!{header_row}: missing or duplicate worksheet headers: {ambiguous}")
            if workbook is not None:
                workbook.update(sheet=tab.title, header_row=header_row,
                                columns={name:get_column_letter(i) for i,name in enumerate(head,1) if name in needed})
            for index,cells in enumerate(rows,header_row+1):
                selected = [(k, c) for k, c in zip(head,cells) if k in needed]
                if not any(c.value is not None for k,c in selected):
                    continue
                for key,cell in selected:
                    if cell.data_type in ("f","e"):
                        raise ValueError(f"{tab.title}!{cell.coordinate}: supply resolved values for {key!r}")
                yield f"{tab.title}!{index}",{k: "" if c.value is None else str(c.value) for k,c in selected}
        finally:
            book.close()
        return
    if getattr(args,"sheet",None):
        raise ValueError("--sheet requires an XLSX source")
    with args.source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if args.source.suffix.lower() == ".tsv" else ",")
        header = reader.fieldnames or []
        needed = {args.group, args.value, *requested}
        if len(header) != len(set(header)) or not needed.issubset(header):
            raise ValueError(f"ambiguous header or missing columns: {needed - set(header)}")
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"incomplete record at line {reader.line_num}")
            yield reader.line_num, row


def weighted_summary(records, args):
    """Frequency weights describe counts; other positive weights define a mean only."""
    inputs, dropped = [], []
    for locator, row in records:
        value = number(row[args.value])
        weight = (sample_count(row[args.weight], locator, allow_zero=True)
                  if args.weight_kind == "frequency" else number(row[args.weight]))
        if weight is not None and weight < 0:
            raise ValueError(f"invalid {args.weight_kind} weight at {locator}")
        if value is None or not weight:
            reason = "missing value" if value is None else "missing weight" if weight is None else "zero weight"
            dropped.append(dict(source=locator, reason=reason))
            continue
        inputs.append(dict(source=locator, value=value, weight=weight))
    accumulate = sum if args.weight_kind == "frequency" else math.fsum
    total = accumulate(item["weight"] for item in inputs)
    n = total if args.weight_kind == "frequency" else len(inputs)
    mean = error = None
    if total:
        mean = math.fsum(item["value"] * (item["weight"] / total) for item in inputs)
        if args.weight_kind == "frequency" and n > 1 and args.error_kind != "NONE":
            ss = math.fsum(item["weight"] * (item["value"] - mean)**2 for item in inputs)
            error = math.sqrt(ss / (n - 1))
            if args.error_kind == "SE":
                error /= math.sqrt(n)
    return dict(n=n, mean=mean, error=error, weight_sum=total, weighted_inputs=inputs, excluded_weights=dropped)


def read_groups(args, excluded=None, workbook=None):
    groups = {}
    subject = getattr(args, "subject", None)
    series = getattr(args, "series", None)
    keys = {}
    for locator, row in source_rows(args,workbook):
        label = str(row[args.group]).strip() if row[args.group] is not None else ""
        if not label:
            raise ValueError(f"missing group at {locator}")
        if series:
            level = "" if row.get(series) is None else str(row[series]).strip()
            if not level:
                raise ValueError(f"missing series at {locator}")
            pair = (label, level)
            label = f"{label} / {level}"
            if keys.setdefault(label, pair) != pair:
                raise ValueError(f"ambiguous group and series at {locator}")
        records = groups.setdefault(label, [])
        if getattr(args, "where", None):
            field, expected = args.where
            if field not in row:
                raise ValueError(f"filter field {field!r} missing at {locator}")
            if str(row[field]).strip() != expected:
                if excluded is not None:
                    excluded.append(dict(group=label, source=locator, field=field, observed=row[field],
                                         required=expected))
                continue
        records.append((locator, row))
    if not groups:
        raise ValueError("no data records")
    order = args.order or list(groups)
    if set(order) != set(groups) or len(order) != len(groups):
        raise ValueError("order must name each group exactly once")
    result = []
    for group in order:
        records = groups[group]
        raw = [number(row[args.value]) for _, row in records]
        units = {}
        lower = upper = None
        weighted = {}
        if getattr(args, "weight", None):
            weighted = weighted_summary(records, args)
            n = weighted.pop("n")
            mean = weighted.pop("mean")
            error = weighted.pop("error")
        elif args.mode == "raw":
            observed = [v for v in raw if v is not None]
            if subject:
                for (locator, row), value in zip(records, raw):
                    key = row.get(subject)
                    if key is None or str(key).strip().lower() in MISSING:
                        if value is not None:
                            raise ValueError(f"missing independent unit {subject!r} at {locator}")
                        continue
                    unit = units.setdefault(str(key).strip(), {"rows": [], "values": [], "missing_rows": []})
                    if value is not None:
                        unit["rows"].append(locator)
                        unit["values"].append(value)
                    else:
                        unit["missing_rows"].append(locator)
                observed = []
                for unit in units.values():
                    unit["mean_source_unit"] = statistics.mean(unit["values"]) if unit["values"] else None
                    if unit["values"]:
                        observed.append(unit["mean_source_unit"])
            n = len(observed)
            mean = statistics.mean(observed) if n else None
            error = statistics.stdev(observed) if n >= 2 else None
            if error is not None and args.error_kind == "SE":
                error /= math.sqrt(n)
        else:
            if len(records) != 1:
                raise ValueError(f"multiple summaries for {group}; resolve source or separate series")
            row = records[0][1]
            mean = raw[0]
            error = number(row[args.error_column]) if args.error_column else None
            n = sample_count(row[args.n_column], records[0][0]) if args.n_column else None
            if args.error_kind == "CI":
                lower = number(row[args.lower_column])
                upper = number(row[args.upper_column])
                if lower is not None and upper is not None and lower > upper:
                    raise ValueError(f"reversed interval in {group}")
            if error is not None and error < 0:
                raise ValueError(f"negative uncertainty for {group}")
        if mean is not None and error is not None:
            lower, upper = mean - error, mean + error
        stats = dict(mean=mean, error=error, lower=lower, upper=upper)
        valid_rows = [i for (i, _), value in zip(records, raw) if value is not None]
        if weighted:
            valid_rows = [entry["source"] for entry in weighted["weighted_inputs"]]
        missing_rows = [i for (i, _), value in zip(records, raw) if value is None]
        result.append(dict(group=group, n=n, rows=valid_rows if args.mode=="raw" else [i for i,_ in records],
                           **({"n_column": args.n_column} if args.n_column else {}),
                           missing_rows=missing_rows, **weighted,
                           **({"independent_units": units} if subject else {}),
                           omitted_raw=raw.count(None) if args.mode=="raw" else 0,
                           **{k: v * args.scale if v is not None else None for k,v in stats.items()}))
    if series:
        for row in result:
            row["category"], row["series"] = keys[row["group"]]
    return result


def show(value):
    return "not reported" if value is None else f"{value:.6g}"


def count_label(row, args):
    if row["n"] is None:
        return "n not reported"
    if "weight_sum" in row:
        if args.weight_kind == "frequency":
            return f"n = {row['n']}, Σw = {row['weight_sum']}"
        return f"rows = {row['n']}, Σw = {show(row['weight_sum'])}"
    suffix = f" ({args.subject})" if getattr(args, "subject", None) else ""
    return f"n = {row['n']}{suffix}"


def numeric_labels(groups):
    """Increase precision only for values whose six-digit labels would coincide."""
    buckets = {}
    for group in groups:
        for key in ("mean", "lower", "upper", "error"):
            v = group[key]
            if v is not None:
                if not math.isfinite(v):
                    raise ValueError("non-finite transformed statistic")
                buckets.setdefault(show(v), set()).add(v)
    labels = {None: show(None)}
    for short, values in buckets.items():
        for v in values:
            labels[v] = short if len(values) == 1 else repr(v)
    return labels


def paired_difference(groups, args):
    before, after = args.paired_change
    by_group = {group["group"]: group for group in groups}
    if before == after or set(by_group) != {before, after}:
        raise ValueError("paired change requires exactly the two named conditions, in before/after order")
    baseline = by_group[before]["independent_units"]
    followup = by_group[after]["independent_units"]
    pairs, omitted = {}, {}
    for unit in dict.fromkeys([*baseline, *followup]):
        b, a = baseline.get(unit, {}), followup.get(unit, {})
        bv, av = b.get("mean_source_unit"), a.get("mean_source_unit")
        evidence = dict(before_rows=b.get("rows", []), after_rows=a.get("rows", []),
                        before_missing=b.get("missing_rows", []), after_missing=a.get("missing_rows", []))
        if av is None or bv is None:
            omitted[unit] = dict(evidence, missing_condition=[label for label, val in
                                  ((before, bv), (after, av)) if val is None])
        else:
            pairs[unit] = dict(evidence, before=bv, after=av, change=(av - bv) * args.scale)
    differences = [pair["change"] for pair in pairs.values()]
    if not differences:
        raise ValueError("no complete pairs for the requested before/after conditions")
    n = len(differences)
    mean = statistics.mean(differences)
    error = statistics.stdev(differences) if n > 1 else None
    if error is not None and args.error_kind == "SE":
        error /= math.sqrt(n)
    return dict(group=f"{after} − {before}", n=n, mean=mean, error=error,
                lower=mean-error if error is not None else None,
                upper=mean+error if error is not None else None,
                rows=[loc for pair in pairs.values() for loc in pair["before_rows"] + pair["after_rows"]],
                missing_rows=[loc for group in groups for loc in group["missing_rows"]],
                omitted_raw=sum(group["omitted_raw"] for group in groups), pairs=pairs, omitted_pairs=omitted)


def paired_by_series(rows, args):
    """A subject ID is local to one series. Never pool or match across strata."""
    if not args.series:
        return [paired_difference(rows, args)]
    strata = {}
    for row in rows:
        strata.setdefault(row["series"], []).append(dict(row, group=row["category"]))
    changes = []
    for level, records in strata.items():
        try:
            summary = paired_difference(records, args)
        except ValueError as exc:
            raise ValueError(f"series {level!r}: {exc}") from exc
        category = summary["group"]
        summary.update(group=f"{category} / {level}", category=category, series=level)
        changes.append(summary)
    return changes


def read_comparisons(args, rows):
    """Bind reported tests only to observed cells. Never infer a reference or significance."""
    import re
    from decimal import Decimal, InvalidOperation
    path = args.comparisons
    if not path:
        return []
    if not path.is_file() or path.resolve() == args.source.resolve():
        raise ValueError("supply a separate comparison table")
    required = {"left", "right", "test", "p_value", "adjustment"}
    if args.series:
        required.update({"left_series", "right_series"})
    cells = {(r.get("category", r["group"]), r.get("series")): i
             for i, r in enumerate(rows, 1) if r["mean"] is not None}
    source_hash = hashlib.sha256(args.source.read_bytes()).hexdigest()
    seen, comparisons = set(), []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t" if path.suffix.lower()==".tsv" else ",")
        header = reader.fieldnames or []
        if len(header) != len(set(header)) or set(header) - {"source_sha256"} != required:
            raise ValueError(f"comparison columns required: {sorted(required)}; optional source_sha256")
        for record in reader:
            loc = f"{path.name} line {reader.line_num}"
            if None in record or any(not v or not v.strip() or "\n" in v or "\r" in v for v in record.values()):
                raise ValueError(f"incomplete comparison at {loc}")
            r = {key: value.strip() for key, value in record.items()}
            if r.get("source_sha256", source_hash) != source_hash:
                raise ValueError(f"comparison source mismatch at {loc}")
            indices = [cells.get((r[side], r.get(side+"_series"))) for side in ("left", "right")]
            if None in indices or len(set(indices)) < 2 or frozenset(indices) in seen:
                raise ValueError(f"unknown, missing, identical or repeated comparison endpoints at {loc}")
            seen.add(frozenset(indices))
            if any(r[k].lower() in MISSING | {"unknown", "unspecified", "?", "不详", "未知"}
                   for k in ("test", "adjustment")):
                raise ValueError(f"missing test or adjustment at {loc}")
            m = re.fullmatch(r"(<=|>=|[=<>]?)\s*((?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)", r["p_value"])
            if not m or len(r["p_value"]) > 48:
                raise ValueError(f"invalid P at {loc}")
            op, raw = m.groups()
            try:
                value = Decimal(raw)
            except InvalidOperation as exc:
                raise ValueError(f"invalid P at {loc}") from exc
            if not 0 <= value <= 1 or (op == "<" and value == 0) or (op == ">" and value == 1):
                raise ValueError(f"P outside valid range at {loc}")
            a, b = [rows[i-1] for i in indices]
            p_label = "P" + ("" if op else "=") + r["p_value"]
            label = f"{a['group']} vs {b['group']}   |   {r['test']}   |   {r['adjustment']}   |   {p_label}"
            comparisons.append(dict(r, source=path.name, line=reader.line_num, indices=indices,
                                    left_rows=a["rows"], right_rows=b["rows"], label=label,
                                    svg_id=f"comparison_{len(comparisons)+1}"))
    if not comparisons:
        raise ValueError("no reported comparisons")
    return comparisons


def make_svg(rows, args, comparisons=()):
    display = numeric_labels(rows)
    values = [r[key] for r in rows if r["mean"] is not None
              for key in ("mean","lower","upper") if r[key] is not None]
    if not values:
        raise ValueError("no reported means")
    lo, hi = min(values+[0]), max(values+[0])
    step0 = (hi-lo or 1) / 5
    power = 10 ** math.floor(math.log10(step0))
    step = next(x * power for x in (1, 2, 5, 10) if x * power >= step0)
    low, high = math.floor(lo / step), math.ceil(hi / step)
    high = max(high, low + 1)
    def label_width(label):
        return sum(14 if ord(c) > 255 else 8 for c in label)
    series = series_key(rows)
    runs = list(category_runs(rows)) if series else []
    complete = all(None not in (r["mean"],r["lower"],r["upper"],r["n"]) for r in rows)
    compact = len(rows)>=5 and complete and not getattr(args,"weight",None) and not getattr(args,"subject",None)
    labels = max(label_width(r["group"]) for r in rows)
    if series:
        labels = max(math.ceil(label_width(name)/(end-start+1)) for name,start,end in runs)
    value_room = 2*(18+max(label_width(display[r["mean"]]) for r in rows))
    def limits(row):
        if None in (row["mean"], row["lower"], row["upper"]):
            return ""
        span = (row["upper"] - row["lower"]) / step * 214 / (high-low)
        if args.error_kind == "CI" or span < 5:
            return f"[{display[row['lower']]}, {display[row['upper']]}]"
        return ""
    value_room = max(value_room, 18 + max(label_width(limits(r)) for r in rows))
    value_room = max(value_room, 12 + max(label_width(count_label(r, args)) for r in rows))
    spacing = max(78 if compact else 155, labels + 18, value_room, 0 if complete else 155)
    if series:
        spacing = max(76, labels + 22, value_room, 0 if complete or args.error_kind=="NONE" else 155)
        for row in rows:
            if row["mean"] is None:
                spacing = max(spacing, 18 + label_width(row["series"] + ": Mean not reported"))
    width, height = max(620, spacing * len(rows) + 120, label_width(args.title)*1.6+110), 390
    left = max(72, 16+max(label_width(show(t*step)) for t in range(low,high+1)))
    width += left-72
    legend_height = 26 if series else 0
    reserve = 40 * len(comparisons) + legend_height
    height += reserve
    if series:
        width = max(width, left + sum(label_width(name) + 44 for name in series) + 40)
        if not complete:
            height += 32
    for comparison in comparisons:
        width = max(width, label_width(comparison["label"]) + 48)
    right, top, bottom = width-32, 86+reserve, 300+reserve
    def y(v):
        return bottom - (v/step-low) * (bottom-top)/(high-low)
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width), height=str(height),
                     viewBox=f"0 0 {width} {height}")
    if getattr(args, "canvas_mm", None):
        w, h = args.canvas_mm
        if not all(math.isfinite(x) and x > 0 for x in (w, h)) or w*h*(args.dpi/25.4)**2 > 80000000:
            raise ValueError("check physical canvas and resolution")
        svg.set("width", f"{w:g}mm")
        svg.set("height", f"{h:g}mm")
    def item(tag, **attrs):
        return ET.SubElement(svg, tag, {k.replace("_", "-"):str(v) for k,v in attrs.items()})
    svg.set("data-scale", str((bottom-top)/(step*(high-low))))
    svg.set("data-zero", str(y(0)))
    sections=[(0,"caption")]
    def text(x, y, s, size=13, anchor="middle", **attrs):
        item("text", x=x, y=y, font_size=size, text_anchor=anchor, font_family="sans-serif",
             fill="#182b35", **attrs).text = s
    def marker(x, y, radius, name, style):
        item("circle",id=name,cx=x,cy=y,r=radius,fill=style["color"])
        if style["marker"] == "ring":
            item("circle",id=name+"_core",cx=x,cy=y,r=radius*0.52,fill="white")
    item("rect", x=0,y=0,width=width,height=height,fill="white")
    text(left,32,args.title,20,"start")
    convention = "Mean with " + args.ci_label if args.error_kind == "CI" else "Mean ± " + args.error_kind
    if getattr(args, "weight", None):
        convention = "Weighted mean" if args.error_kind == "NONE" else "Weighted mean ± " + args.error_kind
        if args.weight_kind == "relative" and args.error_kind != "NONE":
            convention = "Weighted mean (uncertainty unspecified)"
    if args.mode=="summary" and args.error_kind=="NONE":
        convention="Reported mean; uncertainty not reported"
    text(left,59,f"{args.unit}   |   {convention}",14,"start")
    sections.append((len(svg),"series_key"))
    cursor = left
    for name, style in series.items():
        marker(cursor+5, 78, 5, style["svg_id"]+"_dot", style)
        text(cursor+18,83,name,15,"start",id=style["svg_id"])
        cursor += label_width(name) + 44
    # One lane per reported test keeps intersecting and nested spans separate.
    for lane, entry in enumerate(comparisons):
        sections.append((len(svg),f"test_{lane+1}"))
        a,b = [(left+(right-left)*(j-.5)/len(rows)) for j in entry["indices"]]
        yy = 87 + legend_height + 40*lane
        key = entry["svg_id"]
        text(width/2, yy-6, entry["label"], 13, id=key+"_text")
        item("path", id=key, d=f"M {a} {yy+6} V {yy} H {b} V {yy+6}",
             stroke="#27556c", stroke_width=1.5, fill="none")
    sections.append((len(svg),"axes"))
    for tick in range(low,high+1):
        yy=y(tick*step)
        item("line",x1=left,x2=right,y1=yy,y2=yy,stroke="#647580" if tick==0 else "#d5dde0",
             **({"id":"axis-zero"} if series and tick == 0 else {}))
        text(left-10,yy+4,show(tick*step),12,"end")
    note_count = 0
    for i,row in enumerate(rows,1):
        sections.append((len(svg),f"observation_{i}"))
        x=left+(right-left)*(i-0.5)/len(rows)
        mean=row["mean"]
        if not series:
            text(x,bottom+24,row["group"],id=f"group-{i}")
        style = series.get(row.get("series"), {"color":"#195b76", "marker":"solid"})
        stroke = style["color"] if series else "#27556c"
        warnings=[]
        if mean is None:
            warnings.append((row["series"] + ": " if series else "") + "Mean not reported")
        else:
            radius = 4.5
            if row["lower"] is not None and row["upper"] is not None:
                a,b=y(row["upper"]),y(row["lower"])
                # Leave most of a short interval visible beyond the centre marker.
                if b > a:
                    radius = max(1.0, min(radius, 0.20 * (b - a)))
                item("line",id=f"interval-{i}",x1=x,x2=x,y1=a,y2=b,stroke=stroke,stroke_width=2)
                for name,yy in [("upper",a),("lower",b)]:
                    item("line",id=f"{name}-{i}",x1=x-6,x2=x+6,y1=yy,y2=yy,stroke=stroke,stroke_width=2)
            else:
                if args.error_kind == "CI" and (row["lower"] is not None or row["upper"] is not None):
                    missing = "lower" if row["lower"] is None else "upper"
                    warnings.append(f"CI incomplete: {missing} missing")
                elif args.error_kind != "NONE":
                    warnings.append(f"{args.error_kind} unavailable")
            marker(x,y(mean),radius,f"mean-{i}",style)
        warnings.insert(0, count_label(row, args))
        if mean is not None:
            text(x+12,y(mean)+4,display[mean],12,"start",id=f"value-{i}")
        if limits(row):
            warnings.append(limits(row))
        note_count = max(note_count, len(warnings))
        for j, warning in enumerate(warnings):
            attrs = {"data_series":row["series"],"data_category":row["category"]} if series else {}
            text(x,bottom+(23 if series else 46)+j*16,warning,11,id=f"note{j}-{i}",**attrs)
    sections.append((len(svg),"categories"))
    for name, start, end in runs:
        pitch = (right-left)/len(rows)
        x1, x2 = left + (start-1)*pitch, left + end*pitch
        yy = bottom + 17 + 16*note_count
        item("line",x1=x1+7,x2=x2-7,y1=yy,y2=yy,stroke="#9DADB5")
        text((x1+x2)/2, yy+21, name, 15, id=f"category_{start}")
    # Physical point sizes follow the smaller viewBox scale. Preserve the
    # 16-unit line pitch and reject enlargement if labels would cross cells.
    target = getattr(args, "min_font_pt", 0)
    if not math.isfinite(target) or target < 0:
        raise ValueError("invalid minimum point size")
    if target:
        import pymupdf
        factor = min(w/width, h/height)*72/25.4 if args.canvas_mm else 1
        floor = min(15, math.ceil(target/factor*10)/10)
        cell = (right-left)/len(rows)
        for el in svg.findall("text"):
            size = float(el.get("font-size"))
            if size >= floor:
                continue
            anchor = el.get("text-anchor")
            available = (width - 32 if el.get("id","").startswith("comparison_")
                         else cell-8 if anchor == "middle" else left-14 if anchor == "end"
                         else cell/2-16 if el.get("id") else width-left-12)
            extent = sum(floor if ord(c)>255 else pymupdf.get_text_length(c, fontsize=floor)
                         for c in el.text)
            if extent <= available:
                el.set("font-size", str(floor))
    # Preserve exact mark order, coordinates, labels and IDs in editable groups.
    children=list(svg)
    del svg[:]
    for (start,name),(stop,_) in zip(sections,sections[1:]+[(len(children),"")]):
        if stop>start:
            group=ET.SubElement(svg,"g",id="layer_"+name)
            for element in children[start:stop]:
                identifier = element.get("id", "")
                if identifier.startswith("value-"):
                    # The minus sign can disappear into a gridline, especially
                    # near zero. Mask only the label, beyond the CI end caps.
                    baseline = float(element.get("y"))
                    size = float(element.get("font-size"))
                    if any(baseline-size <= y(t*step) <= baseline+size*.3 for t in range(low, high+1)):
                        extent = min((right-left)/(2*len(rows))-10, size*.68*len(element.text)+3)
                        ET.SubElement(group, "rect", id="backdrop-"+identifier,
                                      x=str(float(element.get("x"))-2), y=str(baseline-size-1),
                                      width=str(extent+2), height=str(size*1.3+2), fill="white")
                group.append(element)
    return ET.tostring(svg,encoding="utf-8",xml_declaration=True)


def svg_signatures(root, count):
    """Fingerprint the ordered SVG structure, axis and individual groups, ignoring attribute order."""
    import re
    hashes = [hashlib.sha256() for _ in range(count + 1)]
    for order, el in enumerate(root.iter()):
        match = re.search(r"-(\d+)$", el.get("id", ""))
        index = int(match[1]) if match and len(match[1])<10 else 0
        record = [order,el.tag,sorted(el.items()),el.text if el.text and el.text.strip() else ""]
        hashes[index if index <= count else 0].update(json.dumps(record).encode())
    return [h.hexdigest() for h in hashes]


def audit_marks(path, groups):
    try:
        return _audit_marks(path, groups)
    except (ValueError, TypeError, KeyError, ET.ParseError, OverflowError) as exc:
        return dict(ok=False, failed=["invalid SVG"], groups=[], reason=str(exc))


def _audit_marks(path, groups):
    """Read back point, bound and cap coordinates independently of drawing calls."""
    display = numeric_labels(groups)
    root = ET.parse(path).getroot()
    scale, zero = float(root.get("data-scale")),float(root.get("data-zero"))
    marks = {el.get("id"):el for el in root.iter() if el.get("id")}
    signatures = svg_signatures(root, len(groups))
    failed, index = [], []
    if len(marks) != sum(bool(el.get("id")) for el in root.iter()):
        failed.append("duplicate id")
    if not math.isfinite(scale) or scale <= 0 or not math.isfinite(zero):
        failed.append("invalid scale")
    if groups and signatures[0] != groups[0].get("axis_sha256", signatures[0]):
        failed.append("axis or document changed")
    for i,g in enumerate(groups,1):
        if g.get("series"):
            group = marks.get(f"note0-{i}")
            good = group is not None
        else:
            group = marks.get(f"group-{i}")
            good = group is not None and group.text == g["group"]
        x = float(group.get("x")) if good else math.nan
        good &= signatures[i] == g.get("marks_sha256", signatures[i])
        def near(el,k,v):
            return el is not None and math.isclose(float(el.get(k,"nan")),v,abs_tol=1e-6)
        if g.get("n_column"):
            note = marks.get(f"note0-{i}")
            expected = "n not reported" if g["n"] is None else f"n = {g['n']}"
            good &= near(note, "x", x) and note.text == expected
        mean = g["mean"]
        value,point = marks.get(f"value-{i}"),marks.get(f"mean-{i}")
        if mean is None:
            good &= point is None and value is None
        else:
            good &= near(point,"cx",x) and near(point,"cy",zero-scale*mean) and value is not None and value.text==display[mean]
            good &= near(value,"x",x+12) and near(value,"y",zero-scale*mean+4)
        bar = marks.get(f"interval-{i}")
        complete = mean is not None and None not in (g["lower"],g["upper"])
        if complete:
            good &= near(bar,"x1",x) and near(bar,"x2",x)
        else:
            good &= bar is None
        for bound,ykey in (("lower","y2"),("upper","y1")):
            cap = marks.get(f"{bound}-{i}")
            if complete:
                y = zero-scale*g[bound]
                good &= near(bar,ykey,y) and near(cap,"y1",y) and near(cap,"y2",y) and near(cap,"x1",x-6) and near(cap,"x2",x+6)
            else:
                good &= cap is None
        if not good:
            failed.append(g["group"])
        index.append(dict(group=g["group"],source_rows=g["rows"],source_fields=g.get("source_fields",{}),
                          **({"worksheet":g["worksheet"]} if "worksheet" in g else {}),
                          svg_ids=[key for key in marks if key.endswith(f"-{i}")]))
    failed.extend(audit_series(root, marks, groups, index))
    return dict(ok=not failed,failed=failed,groups=index)


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("--sheet")
    ap.add_argument("--header-row",type=int, help="1-based header row in an XLSX sheet (default 1)")
    ap.add_argument("--mode",choices=["raw","summary"],required=True)
    for name in ("group","value","unit","title"):
        ap.add_argument("--"+name,required=True)
    ap.add_argument("--error-kind",choices=["SD","SE","CI","NONE"],required=True)
    ap.add_argument("--series", help="column identifying the series within each group")
    ap.add_argument("--comparisons", type=Path, help="reported tests in a separate CSV or TSV")
    ap.add_argument("--weight", help="column holding nonnegative weights for raw observations")
    ap.add_argument("--weight-kind", choices=["frequency","relative"], default="relative")
    ap.add_argument("--error-column")
    ap.add_argument("--subject", help="raw mode: average repeated readings within this unit ID and group before computing statistics")
    ap.add_argument("--paired-change", nargs=2, metavar=("BEFORE", "AFTER"),
                    help="raw mode: plot mean within-unit change (after minus before) for complete pairs")
    ap.add_argument("--n-column")
    ap.add_argument("--lower-column")
    ap.add_argument("--upper-column")
    ap.add_argument("--ci-label", default="reported CI", help="confidence level/description stated by the source")
    ap.add_argument("--records-key",help="key containing an array in a JSON object")
    ap.add_argument("--source-unit",help="original unit before multiplicative conversion")
    ap.add_argument("--scale",type=float,default=1.0,help="multiply original values by this factor")
    ap.add_argument("--order",nargs="+")
    ap.add_argument("--where", nargs=2, metavar=("COLUMN", "VALUE"),
                    help="raw records only: retain matching rows and report every exclusion")
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--canvas-mm", nargs=2, type=float)
    ap.add_argument("--min-font-pt",type=float,default=0)
    ap.add_argument("--dpi",type=int,default=300)
    args=ap.parse_args(argv)
    if (args.sheet or args.header_row is not None) and args.source.suffix.lower() != ".xlsx":
        raise ValueError("--sheet and --header-row require an XLSX source")
    if args.header_row is not None and not 1 <= args.header_row <= 1048576:
        raise ValueError("--header-row must be an XLSX row number starting at 1")
    if args.series and args.series in (args.group,args.value,args.subject):
        raise ValueError("series requires a column distinct from group, value and subject")
    if args.comparisons and (args.paired_change or args.where):
        ap.error("comparisons need the original unfiltered group endpoints")
    if args.weight and (args.mode != "raw" or args.subject or args.weight in (args.value, args.group)):
        ap.error("weights need a distinct raw column and cannot be combined with --subject")
    if args.error_kind=="NONE" and args.error_column:
        ap.error("NONE conflicts with an error column")
    if not args.weight and ((args.error_kind == "NONE" and args.mode=="raw") or args.weight_kind == "frequency"):
        ap.error("mean-only or frequency mode requires --weight")
    if args.subject and args.mode != "raw":
        ap.error("--subject applies to raw observations only")
    if args.paired_change and not args.subject:
        ap.error("--paired-change needs --subject and raw observations")
    if args.error_kind == "CI":
        if args.mode!="summary" or not args.lower_column or not args.upper_column or args.error_column:
            ap.error("CI requires supplied summary bounds via --lower-column and --upper-column")
    elif args.lower_column or args.upper_column:
        ap.error("interval bounds require --error-kind CI")
    if not math.isfinite(args.scale) or args.scale <= 0 or (args.scale != 1 and not args.source_unit):
        ap.error("unit conversion requires a finite positive scale and --source-unit")
    if args.mode=="raw" and (args.error_column or args.n_column):
        ap.error("raw mode computes uncertainty and n from individual observations")
    if args.where and args.mode != "raw":
        ap.error("--where applies to raw observations only")
    verify_error_column(args)
    conversion_check=validate_conversion(args)
    excluded = []
    workbook = {}
    rows=read_groups(args, excluded, workbook)
    if args.paired_change:
        rows = paired_by_series(rows, args)
    fields = {key: getattr(args,key) for key in ("group", "series", "value", "subject", "weight",
              "n_column", "error_column", "lower_column", "upper_column") if getattr(args,key)}
    if args.where:
        fields["filter"] = args.where[0]
    for row in rows:
        row["source_fields"] = fields
        if workbook:
            row["worksheet"] = workbook
            if args.mode=="summary":
                index = row["rows"][0].rsplit("!",1)[1]
                row["source_cells"] = {role:workbook["columns"][column]+index for role,column in fields.items()}
        row["error_kind"] = args.error_kind
        row["unit"] = args.unit
        row["source"] = args.source.name
    comparisons = read_comparisons(args, rows)
    svg=make_svg(rows,args,comparisons)
    signatures = svg_signatures(ET.fromstring(svg), len(rows))
    for i, row in enumerate(rows, 1):
        row.update(axis_sha256=signatures[0], marks_sha256=signatures[i])
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"figure.svg").write_bytes(svg)
    export(args.out/"figure.svg",args.dpi)
    method=("Sample SD (n−1)" if args.error_kind=="SD" else "SE = sample SD / sqrt(n)") if args.mode=="raw" else "Reported summaries"
    if args.mode=="summary" and args.error_kind=="NONE":
        method="Reported mean; uncertainty not reported"
    if args.weight:
        method = f"Weighted mean = sum(w x) / sum(w), w = {args.weight}."
        if args.weight_kind == "frequency":
            method += " Integer counts, n = sum(w). Sample variance = sum(w (x - mean)^2) / (n - 1). SE = SD / sqrt(n)."
        else:
            method += " Relative weights. n counts positive-weight rows. No sampling variance was assumed."
    conversion = f" ({args.source_unit} × {args.scale:g} → {args.unit})" if args.scale != 1 else ""
    error_heading = args.ci_label if args.error_kind == "CI" else args.error_kind
    display = numeric_labels(rows)
    notes=[args.title,"",f"Source: {args.source.name}. Unit: {args.unit}{conversion}. {method}.",
           "Columns: " + ", ".join(f"{k} = {v}" for k,v in fields.items()) + ".",
           "",f"| Group | Mean | {error_heading} | n | Source locations | Missing raw values |",
           "|---|---:|---:|---:|---|---:|"]
    for row in rows:
        uncertainty = (f"[{display[row['lower']]}, {display[row['upper']]}]" if args.error_kind=="CI"
                       else display[row["error"]])
        count = "not reported" if row["n"] is None else str(row["n"])
        notes.append("| "+" | ".join([row["group"],display[row["mean"]],uncertainty,count,
                                      ", ".join(map(str,row["rows"])),str(row["omitted_raw"])])+" |")
    for row in rows:
        if args.weight:
            total = row["weight_sum"] if args.weight_kind == "frequency" else show(row["weight_sum"])
            notes.append(f"\n{row['group']} — sum of weights: {total}.")
            for entry in row["excluded_weights"]:
                notes.append(f"- {entry['source']}: {entry['reason']}.")
        if row["missing_rows"]:
            notes.append(f"\nMissing {row['group']} observations at: {row['missing_rows']}.")
    if args.paired_change:
        notes += ["", f"Independent unit: {args.subject}. Within each condition average technical repeats; "
                  f"compute {args.paired_change[1]} minus {args.paired_change[0]} per matched unit. "
                  f"Summarize these differences with {args.error_kind}.",
                  "Before/after means are in " + str(args.source_unit or args.unit) + "."]
        for stratum in rows:
            if args.series:
                notes.append(f"\n### {stratum['series']}\n")
            for name, pair in stratum["pairs"].items():
                notes.append(f"- {name}: {show(pair['before'])} → {show(pair['after'])}; "
                             f"change {show(pair['change'])} {args.unit}; "
                             f"locations {pair['before_rows']} → {pair['after_rows']}.")
            for name, record in stratum["omitted_pairs"].items():
                observed = [*record["before_rows"],*record["after_rows"],*record["before_missing"],*record["after_missing"]]
                notes.append(f"- {name}: incomplete pair; missing {', '.join(record['missing_condition'])}. "
                             f"Source rows {observed}.")
    elif args.subject:
        notes += ["", f"Independent unit: {args.subject}. Within each group, average valid readings per unit; each observed unit counts once in n, mean and uncertainty."]
        for row in rows:
            for name, unit in row["independent_units"].items():
                notes.append(f"- {row['group']} / {name}: {show(unit['mean_source_unit'])} {args.source_unit or args.unit}; locations {unit['rows']}")
    if args.where:
        notes += ["", f"Eligibility: {args.where[0]} = {args.where[1]}. Excluded: {len(excluded)}."]
        for entry in excluded:
            notes.append(f"- {entry['group']}: {args.source.name} at {entry['source']}, "
                         f"{entry['field']}={entry['observed']}.")
    if comparisons:
        notes += ["", "Reported comparisons (copied without recalculation)"]
        for entry in comparisons:
            notes.append(f"- {entry['source']} line {entry['line']}: {entry['label']} "
                         f"({entry['left_rows']} vs {entry['right_rows']})")
    series = series_key(rows)
    if series:
        notes.extend(["", f"Series: {args.series}."])
        for label, item in series.items():
            notes.append(f"- {label}: {item['color']}, {item['marker']}. SVG: {item['svg_id']}.")
    (args.out/"notes.md").write_text("\n".join(notes)+"\n",encoding="utf-8")
    (args.out/"statistics.json").write_text(json.dumps(dict(unit=args.unit,source=args.source.name,
                                                     source_unit=args.source_unit or args.unit,scale=args.scale,
                                                     error_kind=args.error_kind,groups=rows,series_key=series,unit_check=conversion_check,
                                                     independent_unit=args.subject, paired_change=args.paired_change,
                                                     weight=args.weight, weight_kind=args.weight_kind if args.weight else None,
                                                     excluded_records=excluded, comparisons=comparisons, series=args.series),
                                                     ensure_ascii=False,indent=2),encoding="utf-8")


def check_pdf_counts(svg, page, spans, groups):
    """Match each reported sample count at its own SVG position, even if n repeats."""
    import pymupdf
    if not any(g.get("n_column") for g in groups):
        return []
    _, _, width, height = map(float, svg.get("viewBox").split())
    scale = min(page.width / width, page.height / height)
    dx, dy = (page.width - width * scale) / 2, (page.height - height * scale) / 2
    checks = []
    for i, group in enumerate(groups, 1):
        note = svg.find(f".//*[@id='note0-{i}']")
        label = "n not reported" if group["n"] is None else f"n = {group['n']}"
        matches = []
        if note is not None:
            x = dx + scale * float(note.get("x"))
            y = dy + scale * float(note.get("y"))
            for span in spans:
                box = pymupdf.Rect(span["bbox"])
                if (" ".join(span["text"].split()) == label and page.contains(box)
                        and abs((box.x0 + box.x1) / 2 - x) < 1 and abs(span["origin"][1] - y) < 1):
                    matches.append(list(box))
        checks.append(dict(group=group["group"], column=group["n_column"], source_rows=group["rows"],
                           n=group["n"], svg_id=f"note0-{i}", ok=len(matches)==1, pdf_boxes=matches))
    return checks


def run_case(profile, input_dir, out_dir, work_dir, plan_file=None, **kwargs):
    """Run an explicitly mapped interval chart using the standard case entry."""
    import pymupdf
    from kernel.reliability import InputIssue, load_case
    from kernel.util import write_json
    root = Path(input_dir).resolve()
    case = load_case(input_dir)
    if plan_file is not None:
        if not (root/"case.json").is_file():
            raise InputIssue("missing_input:case", "请提供原始 case.json。")
        try:
            spec = json.loads(plan_file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise InputIssue("parse_error:json", f"无法读取绘图计划 {plan_file.name}。") from exc
        if (not isinstance(spec, dict) or not isinstance(spec.get("interval_chart"),dict)
                or not isinstance(spec.get("constraints",{}), dict)
                or spec.keys() - {"interval_chart","constraints"}):
            raise InputIssue("constraint_conflict", "绘图计划只接受 interval_chart 和可选的 constraints 对象。")
        if "interval_chart" in case and spec["interval_chart"] != case["interval_chart"]:
            raise InputIssue("constraint_conflict", "绘图计划不能覆盖工单已有的 interval_chart。")
        constraints = case.get("constraints", {})
        new_constraints = spec.get("constraints", {})
        for field, value in new_constraints.items():
            if field in constraints and value != constraints[field]:
                raise InputIssue("constraint_conflict", f"绘图计划与工单的 {field} 要求冲突。")
            if field not in constraints and field not in {"canvas_mm","formats","min_font_pt","dpi","min_dpi"}:
                raise InputIssue("constraint_conflict", f"无法执行计划中的额外约束 {field}。")
        case = dict(case, interval_chart=spec["interval_chart"],constraints={**constraints, **new_constraints})
    config = case.get("interval_chart")
    if not isinstance(config, dict):
        raise InputIssue("constraint_conflict", "interval_chart 需要表格列映射对象。")
    options = {"sheet","header_row","mode","group","value","unit","title","subject","error_kind","error_column","n_column",
               "lower_column","upper_column","ci_label","records_key","source_unit","scale","order","where","dpi",
               "paired_change","weight","weight_kind","series"}
    if config.keys() - options - {"source","comparisons"}:
        raise InputIssue("constraint_conflict", "interval_chart 包含未知选项。")
    source = (root / str(config.get("source", ""))).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise InputIssue("missing_input:observations", "缺少指定的观测表。")
    output = Path(out_dir)
    argv = [str(source), "--out", str(output)]
    sources = [source]
    if "comparisons" not in config and any(k in ("comparisons", "组间比较") for k in case.get("output_contract", [])):
        raise InputIssue("missing_input:comparisons", "组间比较需要明确指定比较表。")
    if "comparisons" in config:
        table = (root / str(config["comparisons"])).resolve()
        if not table.is_relative_to(root) or not table.is_file():
            raise InputIssue("missing_input:comparisons", "缺少指定的比较表。")
        argv.extend(["--comparisons", str(table)])
        sources.append(table)
    constraints = case.get("constraints", {})
    if "dpi" in constraints and "dpi" in config and int(config["dpi"]) != int(constraints["dpi"]):
        raise InputIssue("constraint_conflict", "绘图配置的 dpi 与工单约束冲突。")
    argv.extend(["--min-font-pt", str(constraints.get("min_font_pt", 0))])
    opts = {"dpi":constraints.get("dpi", 300), **config}
    if opts.get("weight"):
        opts.setdefault("error_kind","NONE")
    opts["dpi"] = max(int(opts["dpi"]), int(constraints.get("min_dpi", 72)))
    if "canvas_mm" in constraints:
        canvas = constraints["canvas_mm"]
        if not isinstance(canvas,list) or len(canvas)!=2:
            raise InputIssue("constraint_conflict","canvas_mm 需要宽、高两个毫米数。")
        argv.extend(["--canvas-mm", *map(str,canvas)])
    for key, value in opts.items():
        if key in options:
            argv.append("--"+key.replace("_","-"))
            argv.extend(map(str, value if isinstance(value, list) else [value]))
    try:
        main(argv)
    except (SystemExit, ValueError, KeyError, TypeError, OverflowError) as exc:
        raise InputIssue("constraint_conflict", f"检查观测表、分组及误差定义：{exc}") from exc
    stats = json.loads((output/"statistics.json").read_text(encoding="utf-8"))
    groups = stats["groups"]
    required_values = ("mean",) if stats["error_kind"] == "NONE" else ("mean","lower","upper")
    missing = [dict(group=g["group"],reason="missing mean or complete interval")
               for g in groups if any(g[k] is None for k in required_values)]
    missing_counts = [dict(group=g["group"], column=g["n_column"], source_rows=g["rows"],
                           reason="missing reported sample count")
                      for g in groups if g.get("n_column") and g["n"] is None]
    missing.extend(missing_counts)
    if stats["unit_check"]["verification"]=="manual_review":
        missing.append(dict(reason="unverified unit conversion",detail=stats["unit_check"]))
    paths = ["figure.svg","figure.pdf","figure.png"]
    requested = {str(fmt).lower().lstrip(".") for fmt in constraints.get("formats",[])}
    for fmt in sorted(requested & {"tif","tiff"}):
        try:
            from PIL import Image
            filename = "figure."+fmt
            with Image.open(output/"figure.png") as original:
                original.save(output/filename,format="TIFF",compression="tiff_lzw",dpi=(opts["dpi"],)*2)
                with Image.open(output/filename) as back:
                    if (back.size==original.size and back.tobytes()==original.tobytes() and
                            all(abs(v-opts["dpi"])<1 for v in back.info.get("dpi",(0,0)))):
                        paths.append(filename)
        except (ImportError,OSError,ValueError):
            pass
    svg_root = ET.parse(output/"figure.svg").getroot()
    with pymupdf.open(output/"figure.pdf") as doc:
        pages = doc.page_count
        size_mm = [round(x*25.4/72,3) for x in (doc[0].rect.width,doc[0].rect.height)]
        lines = [line for b in doc[0].get_text("dict",flags=0)["blocks"] for line in b.get("lines",[])]
        spans = [s for line in lines for s in line["spans"] if s["text"].strip()]
        min_font = min((s["size"] for s in spans),default=0)
        count_checks = check_pdf_counts(svg_root, doc[0].rect, spans, groups)
        series_check = check_pdf_series(svg_root, doc[0], groups)
        comparison_checks = []
        boxes = []
        for test in stats["comparisons"]:
            label = " ".join(test["label"].split())
            # A single multilingual label often contains several embedded fonts.
            matches = [pymupdf.Rect(line["bbox"]) for line in lines if
                       " ".join("".join(s["text"] for s in line["spans"]).split()) == label]
            good = (len(matches) == 1 and doc[0].rect.contains(matches[0]) and
                    not any(matches[0].intersects(box) for box in boxes))
            boxes.extend(matches)
            comparison_checks.append(dict(svg_id=test["svg_id"], line=test["line"], ok=good,
                                          pdf_boxes=[list(box) for box in matches]))
    pix = pymupdf.Pixmap(str(output/"figure.png"))
    checks = {"svg": svg_root.tag.endswith("svg"), "pdf_pages":pages,
              "page_mm":size_mm, "png_pixels":[pix.width,pix.height], "dpi":opts["dpi"]}
    checks["comparisons"] = comparison_checks
    if series_check:
        checks["series"] = series_check
        if not series_check["ok"]:
            missing.append(dict(reason="PDF series legend or mark mismatch", failed=series_check["failed"]))
    checks["sample_counts"] = count_checks
    for check in count_checks:
        if not check["ok"]:
            missing.append(dict(reason="sample count missing, misplaced or clipped in PDF", group=check["group"]))
    for check in comparison_checks:
        if not check["ok"]:
            missing.append(dict(reason="comparison label absent, clipped or overlapping in PDF", line=check["line"]))
    checks["min_font_pt"] = round(min_font,3)
    checks["font_ok"] = min_font+0.01 >= float(constraints.get("min_font_pt",0))
    checks["unit_check"]=stats["unit_check"]
    checks["binding"] = audit_marks(output/"figure.svg",groups)
    checks["size_ok"] = all(abs(float(x)-y)<0.02 for x,y in zip(constraints.get("canvas_mm",size_mm),size_mm))
    artifacts = {"editable":paths[0],"exports":[{"path":p,"format":Path(p).suffix[1:]} for p in paths],
                 "previews":["figure.png"],"statistics":"statistics.json","notes":"notes.md",
                 "recipe":"chart_recipe.json"}
    write_json(str(output/"chart_recipe.json"), {"interval_chart": config, "constraints": constraints})
    source_info = [{"file":f.relative_to(root).as_posix(),"sha256":hashlib.sha256(f.read_bytes()).hexdigest()}
                   for f in sources]
    case_files = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
                  for f in (root/"case.json", root/"task.md") if f.is_file()}
    changes = [{"what":"按列映射读取原始观测并计算分组统计。" if config["mode"]=="raw"
                else "按列映射采用工作表报告的汇总量，保留误差定义。","source":source_info[0]["file"],
                "recipe":"chart_recipe.json","source_unit":stats["source_unit"],"unit":stats["unit"],
                "scale":stats["scale"],"excluded":len(stats["excluded_records"])}]
    from kernel.contract import plan, CORE_FIELDS, DELIVERIES, delivery_value
    contents = {"artifacts":artifacts,"figure":artifacts,"export":checks,"export_checks":checks,"sources":source_info,"numerics":groups, "comparisons":stats["comparisons"],
                "legend":{"groups":[g["group"] for g in groups],"unit":stats["unit"],"error_kind":stats["error_kind"],
                          "series_column":stats["series"],"series":stats["series_key"]},
                "uncertainty":missing,"notes":"notes.md"}
    contents.update({
        "editable_source":artifacts["editable"], "可编辑源文件":artifacts["editable"],
        "exports":artifacts["exports"], "导出件":{"files":artifacts["exports"],"checks":checks},
        "data_mapping":groups, "source_mapping":groups,
        "来源与修改记录":{"sources":source_info,"change_log":changes,"mapping":"statistics.json"},
        "change_log":changes,
    })
    result = {}
    mapped = []
    for row in plan(case.get("output_contract", [])):
        key = row["field"]
        handler = key if key in contents else {"图表":"figure","数据映射表":"numerics","统计标注":"comparisons" if stats["comparisons"] else "numerics","组间比较":"comparisons"}.get(key,row["handler"])
        if key in CORE_FIELDS:
            mapped.append(key)
        elif key not in contents and handler in DELIVERIES:
            value=delivery_value(handler,artifacts,checks,source_info,changes,key)
            if value:
                result[key]=value
                mapped.append(key)
        elif handler in contents:
            result[key] = contents[handler]
            mapped.append(key)
    fields = len(case.get("output_contract", []))
    missing_formats = sorted(requested - {Path(p).suffix[1:] for p in paths})
    if not checks["font_ok"]:
        missing.append({"reason":"PDF text below minimum point size","observed":checks["min_font_pt"]})
    incomplete_pairs = bool(stats["paired_change"] and any(row["n"]<2 for row in groups))
    incomplete_weights = bool(stats["weight"] and missing)
    ok = len(mapped)==fields and not missing_formats and pages==1 and checks["svg"] and not missing and checks["binding"]["ok"] and checks["size_ok"]
    unhandled = [key for key in case.get("output_contract",[]) if key not in mapped]
    if unhandled:
        missing.append({"reason":"unmapped output fields","fields":unhandled})
        for key in unhandled:
            result[key]={"status":"unresolved","field":key}
    if missing_formats:
        missing.append({"reason":"requested export unavailable","formats":missing_formats})
    reason = "按源数据完成统计与导出。" if ok else "工单所需的字段或导出格式未全部满足。"
    if missing and not missing_formats and not unhandled:
        reason = "缺少均值或完整误差，保留原始缺失记录，未补零。"
    if not checks["binding"]["ok"] or not checks["size_ok"]:
        reason = "图元位置或导出尺寸校验失败。"
    if stats["unit_check"]["verification"]=="manual_review":
        reason="该单位换算超出自动核对范围。图中采用工单倍率，请核对原单位、目标单位及换算关系。"
    if incomplete_pairs:
        reason = "有组别仅一组完整配对，已绘制观测差值，样本 SD 和 SE 无法估计。"
    if incomplete_weights:
        reason = "部分组无有效权重，或缺少计算所需误差的依据。相对权重仅确定均值，频数须由原始材料明确指定。"
    if missing_counts:
        reason = "指定的样本量列存在缺报，图中已标示。请按 uncertainty 中的组别和源行核对原表。"
    if any(not check["ok"] for check in count_checks):
        reason = "PDF 中的样本量标注缺失、位置错误或被裁切。请对照源行复核导出。"
    if any(not check["ok"] for check in comparison_checks):
        reason = "PDF 中的比较标注缺失、超出页面或相互重叠。"
    if series_check and not series_check["ok"]:
        reason = "PDF 系列名称、位置或颜色未通过回读。请按 export_checks.series 检查图例、图元及标注。"
    if not checks["font_ok"]:
        reason = "PDF 实测字号未达指定下限。请增大画布或分面，勿直接缩印。"
    result.update(case_id=case.get("case_id") or case.get("id") or "unknown",status="success" if ok else "partial",
                  artifacts=artifacts,qa={"independent_unit":stats["independent_unit"]},export_checks=checks,
                  sources=source_info,comparisons=stats["comparisons"],uncertainty=missing, missing_formats=missing_formats,
                  reason_code=None if ok else "constraint_conflict",
                  reason=reason,
                  change_log=changes, case_files=case_files,
                  _contract_report={"covered":len(mapped),"fields":fields,"mapped":mapped,"fallback":len(unhandled),"unresolved":unhandled})
    write_json(str(output/"selfcheck.json"),{"ok":ok,"checks":checks})
    write_json(str(output/"result.json"),result)
    return result


if __name__=="__main__":
    main()
