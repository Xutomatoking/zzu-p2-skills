"""Plot independent group means with explicitly named SD or SE from CSV/TSV."""
import argparse
import csv
import json
import math
import statistics
from pathlib import Path
from xml.etree import ElementTree as ET

from figure_exports import export


MISSING = {"", "na", "n/a", "nan", "nr", "not reported", "缺报", "未报告", "—"}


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


def source_rows(args):
    requested = [key for key in (args.error_column, args.n_column, args.lower_column, args.upper_column) if key]
    if args.source.suffix.lower() == ".json":
        data = json.loads(args.source.read_text(encoding="utf-8-sig"))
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


def read_groups(args, excluded=None):
    groups = {}
    subject = getattr(args, "subject", None)
    for locator, row in source_rows(args):
        label = str(row[args.group]).strip() if row[args.group] is not None else ""
        if not label:
            raise ValueError(f"missing group at {locator}")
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
        if args.mode == "raw":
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
            n = number(row[args.n_column]) if args.n_column else None
            if args.error_kind == "CI":
                lower = number(row[args.lower_column])
                upper = number(row[args.upper_column])
                if lower is not None and upper is not None and lower > upper:
                    raise ValueError(f"reversed interval in {group}")
            if error is not None and error < 0:
                raise ValueError(f"negative uncertainty for {group}")
            if n is not None and (n < 1 or not n.is_integer()):
                raise ValueError(f"invalid sample count for {group}")
        if mean is not None and error is not None:
            lower, upper = mean - error, mean + error
        stats = dict(mean=mean, error=error, lower=lower, upper=upper)
        valid_rows = [i for (i, _), value in zip(records, raw) if value is not None]
        missing_rows = [i for (i, _), value in zip(records, raw) if value is None]
        result.append(dict(group=group, n=n, rows=valid_rows if args.mode=="raw" else [i for i,_ in records],
                           missing_rows=missing_rows,
                           **({"independent_units": units} if subject else {}),
                           omitted_raw=raw.count(None) if args.mode=="raw" else 0,
                           **{k: v * args.scale if v is not None else None for k,v in stats.items()}))
    return result


def show(value):
    return "not reported" if value is None else f"{value:.6g}"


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


def make_svg(rows, args):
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
    width, height = max(620, 115 * len(rows) + 120), 390
    left, right, top, bottom = 72, width-32, 86, 300
    def y(v):
        return bottom - (v/step-low) * (bottom-top)/(high-low)
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg", width=str(width), height=str(height),
                     viewBox=f"0 0 {width} {height}")
    def item(tag, **attrs):
        return ET.SubElement(svg, tag, {k.replace("_", "-"):str(v) for k,v in attrs.items()})
    def text(x, y, s, size=13, anchor="middle", **attrs):
        item("text", x=x, y=y, font_size=size, text_anchor=anchor, font_family="sans-serif",
             fill="#182b35", **attrs).text = s
    item("rect", x=0,y=0,width=width,height=height,fill="white")
    text(left,32,args.title,20,"start")
    convention = "Mean with " + args.ci_label if args.error_kind == "CI" else "Mean ± " + args.error_kind
    text(left,59,f"{args.unit}   |   {convention}",14,"start")
    for tick in range(low,high+1):
        yy=y(tick*step)
        item("line",x1=left,x2=right,y1=yy,y2=yy,stroke="#647580" if tick==0 else "#d5dde0")
        text(left-10,yy+4,show(tick*step),12,"end")
    for i,row in enumerate(rows,1):
        x=left+(right-left)*(i-0.5)/len(rows)
        mean=row["mean"]
        text(x,bottom+24,row["group"])
        warnings=[]
        if mean is None:
            warnings.append("Mean not reported")
        else:
            radius = 4.5
            if row["lower"] is not None and row["upper"] is not None:
                a,b=y(row["upper"]),y(row["lower"])
                # Leave most of a short interval visible beyond the centre marker.
                if b > a:
                    radius = max(1.0, min(radius, 0.20 * (b - a)))
                item("line",id=f"interval-{i}",x1=x,x2=x,y1=a,y2=b,stroke="#27556c",stroke_width=2)
                for name,yy in [("upper",a),("lower",b)]:
                    item("line",id=f"{name}-{i}",x1=x-6,x2=x+6,y1=yy,y2=yy,stroke="#27556c",stroke_width=2)
            else:
                if args.error_kind == "CI" and (row["lower"] is not None or row["upper"] is not None):
                    missing = "lower" if row["lower"] is None else "upper"
                    warnings.append(f"CI incomplete: {missing} missing")
                else:
                    warnings.append(f"{args.error_kind} unavailable")
            item("circle",id=f"mean-{i}",cx=x,cy=y(mean),r=radius,fill="#195b76")
        if row["n"] is None:
            warnings.append("n not reported")
        elif getattr(args, "subject", None):
            warnings.insert(0, f"n = {show(row['n'])} ({args.subject})")
        for j, warning in enumerate(warnings):
            text(x,bottom+46+j*16,warning,11)
    return ET.tostring(svg,encoding="utf-8",xml_declaration=True)


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source",type=Path)
    ap.add_argument("--mode",choices=["raw","summary"],required=True)
    for name in ("group","value","unit","title"):
        ap.add_argument("--"+name,required=True)
    ap.add_argument("--error-kind",choices=["SD","SE","CI"],required=True)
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
    ap.add_argument("--dpi",type=int,default=300)
    args=ap.parse_args(argv)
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
    excluded = []
    rows=read_groups(args, excluded)
    if args.paired_change:
        rows = [paired_difference(rows, args)]
    svg=make_svg(rows,args)
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/"figure.svg").write_bytes(svg)
    export(args.out/"figure.svg",args.dpi)
    method=("Sample SD (n−1)" if args.error_kind=="SD" else "SE = sample SD / sqrt(n)") if args.mode=="raw" else "Reported summaries"
    conversion = f" ({args.source_unit} × {args.scale:g} → {args.unit})" if args.scale != 1 else ""
    error_heading = args.ci_label if args.error_kind == "CI" else args.error_kind
    notes=[args.title,"",f"Source: {args.source.name}. Unit: {args.unit}{conversion}. {method}.",
           "",f"| Group | Mean | {error_heading} | n | Source locations | Missing raw values |",
           "|---|---:|---:|---:|---|---:|"]
    for row in rows:
        uncertainty = (f"[{show(row['lower'])}, {show(row['upper'])}]" if args.error_kind=="CI"
                       else show(row["error"]))
        notes.append("| "+" | ".join([row["group"],show(row["mean"]),uncertainty,show(row["n"]),
                                      ", ".join(map(str,row["rows"])),str(row["omitted_raw"])])+" |")
    for row in rows:
        if row["missing_rows"]:
            notes.append(f"\nMissing {row['group']} observations at: {row['missing_rows']}.")
    if args.paired_change:
        notes += ["", f"Independent unit: {args.subject}. Within each condition average technical repeats; "
                  f"compute {args.paired_change[1]} minus {args.paired_change[0]} per matched unit. "
                  f"Summarize these differences with {args.error_kind}.",
                  "Before/after means are in " + str(args.source_unit or args.unit) + "."]
        for name, pair in rows[0]["pairs"].items():
            notes.append(f"- {name}: {show(pair['before'])} → {show(pair['after'])}; "
                         f"change {show(pair['change'])} {args.unit}; "
                         f"locations {pair['before_rows']} → {pair['after_rows']}.")
        for name, record in rows[0]["omitted_pairs"].items():
            notes.append(f"- {name}: incomplete pair; missing {', '.join(record['missing_condition'])}.")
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
    (args.out/"notes.md").write_text("\n".join(notes)+"\n",encoding="utf-8")
    (args.out/"statistics.json").write_text(json.dumps(dict(unit=args.unit,source=args.source.name,
                                                     source_unit=args.source_unit or args.unit,scale=args.scale,
                                                     error_kind=args.error_kind,groups=rows,
                                                     independent_unit=args.subject, paired_change=args.paired_change,
                                                     excluded_records=excluded),
                                                     ensure_ascii=False,indent=2),encoding="utf-8")


def run_case(profile, input_dir, out_dir, work_dir, **kwargs):
    """Run an explicitly mapped interval chart using the standard case entry."""
    import hashlib
    import pymupdf
    from kernel.reliability import InputIssue, load_case
    from kernel.util import write_json
    root = Path(input_dir).resolve()
    case = load_case(input_dir)
    config = case["interval_chart"]
    if not isinstance(config, dict):
        raise InputIssue("constraint_conflict", "interval_chart 需要表格列映射对象。")
    options = {"mode","group","value","unit","title","subject","error_kind","error_column","n_column",
               "lower_column","upper_column","ci_label","records_key","source_unit","scale","order","where","dpi",
               "paired_change"}
    if config.keys() - options - {"source"}:
        raise InputIssue("constraint_conflict", "interval_chart 包含未知选项。")
    source = (root / str(config.get("source", ""))).resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise InputIssue("missing_input:observations", "缺少指定的观测表。")
    output = Path(out_dir)
    argv = [str(source), "--out", str(output)]
    constraints = case.get("constraints", {})
    opts = {"dpi":constraints.get("dpi", 300), **config}
    opts["dpi"] = max(int(opts["dpi"]), int(constraints.get("min_dpi", 72)))
    for key, value in opts.items():
        if key in options:
            argv.append("--"+key.replace("_","-"))
            argv.extend(map(str, value if isinstance(value, list) else [value]))
    try:
        main(argv)
    except (SystemExit, ValueError, KeyError, TypeError) as exc:
        raise InputIssue("constraint_conflict", f"检查观测表、分组及误差定义：{exc}") from exc
    stats = json.loads((output/"statistics.json").read_text(encoding="utf-8"))
    groups = stats["groups"]
    missing = [dict(group=g["group"],reason="missing mean or complete interval")
               for g in groups if any(g[k] is None for k in ("mean","lower","upper"))]
    paths = ["figure.svg","figure.pdf","figure.png"]
    with pymupdf.open(output/"figure.pdf") as doc:
        pages = doc.page_count
    pix = pymupdf.Pixmap(str(output/"figure.png"))
    checks = {"svg": ET.parse(output/paths[0]).getroot().tag.endswith("svg"), "pdf_pages":pages,
              "png_pixels":[pix.width,pix.height], "dpi":opts["dpi"]}
    artifacts = {"editable":paths[0],"exports":[{"path":p,"format":Path(p).suffix[1:]} for p in paths],
                 "previews":[paths[-1]],"statistics":"statistics.json","notes":"notes.md"}
    source_info = {"file":source.relative_to(root).as_posix(),"sha256":hashlib.sha256(source.read_bytes()).hexdigest()}
    from kernel.contract import plan
    contents = {"artifacts":artifacts,"figure":artifacts,"export":checks,"export_checks":checks,"sources":[source_info],"numerics":groups,
                "legend":{"groups":[g["group"] for g in groups],"unit":stats["unit"],"error_kind":stats["error_kind"]},
                "uncertainty":missing,"notes":"notes.md"}
    result = {}
    mapped = []
    for row in plan(case.get("output_contract", [])):
        key = row["field"]
        handler = key if key in contents else {"图表":"figure","数据映射表":"numerics","统计标注":"numerics"}.get(key,row["handler"])
        if handler in contents:
            result[key] = contents[handler]
            mapped.append(key)
    fields = len(case.get("output_contract", []))
    requested = set(case.get("constraints",{}).get("formats", []))
    missing_formats = sorted(requested - {"svg","pdf","png"})
    incomplete_pairs = bool(stats["paired_change"] and missing)
    ok = len(mapped)==fields and not missing_formats and pages==1 and checks["svg"] and not incomplete_pairs
    unhandled = [key for key in case.get("output_contract",[]) if key not in mapped]
    if unhandled:
        missing.append({"reason":"unmapped output fields","fields":unhandled})
    if missing_formats:
        missing.append({"reason":"requested export unavailable","formats":missing_formats})
    reason = "按源数据完成统计与导出。" if ok else "工单所需的字段或导出格式未全部满足。"
    if incomplete_pairs:
        reason = "仅一组完整配对；已绘制观测差值，样本 SD 和 SE 无法估计。"
    result.update(case_id=case.get("case_id") or case.get("id") or "unknown",status="success" if ok else "partial",
                  artifacts=artifacts,qa={"independent_unit":stats["independent_unit"]},export_checks=checks,
                  sources=[source_info],uncertainty=missing, missing_formats=missing_formats,
                  reason_code=None if ok else "constraint_conflict",
                  reason=reason,
                  change_log=[{"what":"从原表计算并绘制分组均值与指定区间。","source":source_info["file"]}],
                  _contract_report={"covered":len(mapped),"fields":fields,"mapped":mapped,"fallback":0})
    write_json(str(output/"selfcheck.json"),{"ok":ok,"checks":checks})
    write_json(str(output/"result.json"),result)
    return result


if __name__=="__main__":
    main()
