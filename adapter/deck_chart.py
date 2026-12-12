"""Native PowerPoint charts of a deck slide (c:chartSpace parts).

A slide's "chart" ({"type", "unit", "categories", "series": [{"name", "values",
"display"}], "points": [{"label", "value", "display"}]}, task_report._deck_chart; a
"Chart:" line of a chat answer gives the points only) becomes a chart part the slide
reaches through a graphic frame. The data are literals (c:strLit, c:numLit): no
formula, no embedded workbook (ooxml_guard refuses embeddings), so the chart cannot
be edited as a spreadsheet, but every viewer draws it. Each value carries the text
the report shows ("84,6%") as its data label; the colours are the theme's accents,
so a company master colours the chart too.
"""

import math

import docgen

C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CHART_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
TYPES = ("bar", "line", "pie")
MAX_POINTS = 12
MAX_SERIES = 3
LABEL_SIZE = 1200
AXIS_SIZE = 1100
GRID = "D9D9D9"


def _text(value):
    return docgen.escape(docgen._xml_clean(value), {'"': '&quot;'})


def _number(value):
    text = "%.6f" % value
    return text.rstrip("0").rstrip(".") or "0"


def scale(values):
    """(floor, zoomed) of the value axis. Values clustered far from zero
    (99.79-99.87%) all look alike on a zero axis, so there the axis starts below
    the data; its labels show where, since a cropped axis exaggerates."""
    lo, hi = min(values), max(values)
    spread = hi - lo
    if lo > 0 and spread > 0 and spread < hi * 0.25:
        step = 10 ** math.floor(math.log10(spread))
        return max(0.0, round(math.floor((lo - spread * 0.6) / step) * step, 10)), True
    return min(0.0, lo), False


def data(chart):
    """(type, categories, series) of a slide's chart, or None when it has fewer than
    two points. A pie takes one series of positive values; else it is a bar chart."""
    chart = chart or {}
    categories = [str(c) for c in chart.get("categories") or []]
    series = []
    for item in chart.get("series") or []:
        values = [float(v) for v in item.get("values") or []]
        shown = list(item.get("display") or [])
        series.append({"name": str(item.get("name") or ""), "values": values,
                       "display": [str(shown[i]) if i < len(shown) and shown[i] not in
                                   (None, "") else _number(v) for i, v in enumerate(values)]})
    if not (categories and series):
        points = chart.get("points") or []
        categories = [str(p.get("label") or "") for p in points]
        series = [{"name": str(chart.get("unit") or ""),
                   "values": [float(p["value"]) for p in points],
                   "display": [str(p.get("display") or _number(p["value"])) for p in points]}]
    count = min(len(categories), MAX_POINTS)
    series = [dict(s, values=s["values"][:count], display=s["display"][:count])
              for s in series[:MAX_SERIES] if len(s["values"]) >= count]
    if count < 2 or not series:
        return None
    kind = chart.get("type") if chart.get("type") in TYPES else "bar"
    if kind == "pie" and (len(series) > 1 or min(series[0]["values"]) <= 0):
        kind = "bar"
    return kind, categories[:count], series


def _text_props(size, lang, bold=False):
    return ('<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="%d" b="%d">'
            '<a:solidFill><a:schemeClr val="tx1"><a:lumMod val="75000"/><a:lumOff val="25000"/>'
            '</a:schemeClr></a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:pPr>'
            '<a:endParaRPr lang="%s"/></a:p></c:txPr>' % (size, 1 if bold else 0, lang))


def _rich(text, size, lang, bold=False):
    return ('<c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="%d" b="%d"/>'
            '</a:pPr><a:r><a:rPr lang="%s" sz="%d" b="%d"><a:latin typeface="+mn-lt"/></a:rPr>'
            '<a:t>%s</a:t></a:r></a:p></c:rich></c:tx>'
            % (size, 1 if bold else 0, lang, size, 1 if bold else 0, _text(text)))


def _fill(accent):
    return '<a:solidFill><a:schemeClr val="accent%d"/></a:solidFill>' % accent


def _labels(series, position, lang):
    """The data labels: each point's text as the report shows it."""
    flags = ('<c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/>'
             '<c:showSerName val="0"/><c:showPercent val="0"/><c:showBubbleSize val="0"/>')
    points = "".join(
        '<c:dLbl><c:idx val="%d"/>%s<c:dLblPos val="%s"/>%s</c:dLbl>'
        % (index, _rich(shown, LABEL_SIZE, lang, bold=True), position, flags)
        for index, shown in enumerate(series["display"]))
    return '<c:dLbls>%s%s<c:dLblPos val="%s"/>%s</c:dLbls>' % (
        points, _text_props(LABEL_SIZE, lang, bold=True), position, flags)


def _literals(categories, values):
    cat = "".join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (i, _text(c))
                  for i, c in enumerate(categories))
    val = "".join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (i, _number(v))
                  for i, v in enumerate(values))
    return ('<c:cat><c:strLit><c:ptCount val="%d"/>%s</c:strLit></c:cat>'
            '<c:val><c:numLit><c:formatCode>General</c:formatCode><c:ptCount val="%d"/>%s'
            '</c:numLit></c:val>' % (len(categories), cat, len(values), val))


def _series(kind, index, item, categories, labelled, lang):
    head = '<c:idx val="%d"/><c:order val="%d"/>' % (index, index)
    if item["name"]:
        head += '<c:tx><c:v>%s</c:v></c:tx>' % _text(item["name"])
    accent = index % 6 + 1
    if kind == "pie":
        points = "".join(
            '<c:dPt><c:idx val="%d"/><c:bubble3D val="0"/><c:spPr>%s<a:ln w="19050">'
            '<a:solidFill><a:schemeClr val="bg1"/></a:solidFill></a:ln></c:spPr></c:dPt>'
            % (i, _fill(i % 6 + 1)) for i in range(len(categories)))
        return '<c:ser>%s%s%s%s</c:ser>' % (
            head, points, _labels(item, "outEnd", lang), _literals(categories, item["values"]))
    labels = _labels(item, "outEnd" if kind == "bar" else "t", lang) if labelled else ""
    if kind == "line":
        return ('<c:ser>%s<c:spPr><a:ln w="38100" cap="rnd">%s<a:round/></a:ln></c:spPr>'
                '<c:marker><c:symbol val="circle"/><c:size val="7"/><c:spPr>%s<a:ln>%s</a:ln>'
                '</c:spPr></c:marker>%s%s<c:smooth val="0"/></c:ser>'
                % (head, _fill(accent), _fill(accent), _fill(accent), labels,
                   _literals(categories, item["values"])))
    return ('<c:ser>%s<c:spPr>%s</c:spPr><c:invertIfNegative val="0"/>%s%s</c:ser>'
            % (head, _fill(accent), labels, _literals(categories, item["values"])))


def _shown_number(text):
    text = str(text).replace("\u2212", "-").replace("\u00a0", "").replace(" ", "")
    text = text.rstrip("%").replace(",", ".")
    try:
        return float(text), len(text.split(".")[1]) if "." in text else 0
    except ValueError:
        return None, 0


def axis_format(series, zoomed=False):
    """The value axis's number format: a percent when every label shows one (0.609 shown
    "60,9%" reads 0%, a percentage point 8 shown "8%" reads 0"%"), else General, so the
    axis does not read 0,6 under a bar labelled 60,9%. Whole percents, but the labels'
    decimals on an axis zoomed to the data (scale)."""
    pairs = [(value, shown) for item in series
             for value, shown in zip(item["values"], item["display"])]
    if not pairs or not all(str(shown).strip().endswith("%") for _, shown in pairs):
        return "General"
    read = [(value,) + _shown_number(shown) for value, shown in pairs]
    if any(number is None for _, number, _ in read):
        return "General"
    decimals = max(places for _, _, places in read)
    tail = "." + "0" * decimals if decimals and zoomed else ""
    if all(abs(number - value * 100) <= 0.6 * 10 ** -decimals for value, number, _ in read):
        return "0%s%%" % tail
    if all(abs(number - value) <= 0.6 * 10 ** -decimals for value, number, _ in read):
        return '0%s"%%"' % tail
    return "General"


def _axes(floor, lang, fmt="General"):
    scaling = '<c:orientation val="minMax"/>'
    if floor is not None:
        scaling += '<c:min val="%s"/>' % _number(floor)
    line = '<c:spPr><a:ln w="9525"><a:solidFill><a:srgbClr val="BFBFBF"/></a:solidFill></a:ln></c:spPr>'
    return ('<c:catAx><c:axId val="500"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            '<c:delete val="0"/><c:axPos val="b"/><c:numFmt formatCode="General" sourceLinked="0"/>'
            '<c:majorTickMark val="none"/><c:minorTickMark val="none"/><c:tickLblPos val="low"/>'
            '%s%s<c:crossAx val="501"/><c:crosses val="autoZero"/><c:auto val="1"/>'
            '<c:lblAlgn val="ctr"/><c:lblOffset val="100"/><c:noMultiLvlLbl val="0"/></c:catAx>'
            '<c:valAx><c:axId val="501"/><c:scaling>%s</c:scaling><c:delete val="0"/>'
            '<c:axPos val="l"/><c:majorGridlines><c:spPr><a:ln w="6350"><a:solidFill>'
            '<a:srgbClr val="%s"/></a:solidFill></a:ln></c:spPr></c:majorGridlines>'
            '<c:numFmt formatCode="%s" sourceLinked="0"/><c:majorTickMark val="none"/>'
            '<c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:spPr><a:ln><a:noFill/>'
            '</a:ln></c:spPr>%s<c:crossAx val="500"/><c:crosses val="autoZero"/>'
            '<c:crossBetween val="between"/></c:valAx>'
            % (line, _text_props(AXIS_SIZE, lang), scaling, GRID, _text(fmt),
               _text_props(AXIS_SIZE, lang)))


def part(chart, lang="en-US"):
    """The chart part (bytes) of a slide's chart, or None when it has fewer than two
    points. Values clustered far from zero start the value axis below the data
    (scale)."""
    shape = data(chart)
    if shape is None:
        return None
    kind, categories, series = shape
    labelled = len(series) == 1
    legend = kind == "pie" or len(series) > 1
    if kind == "pie":
        plot = ('<c:pieChart><c:varyColors val="1"/>%s<c:firstSliceAng val="0"/></c:pieChart>'
                % _series(kind, 0, series[0], categories, True, lang))
    else:
        body = "".join(_series(kind, i, item, categories, labelled, lang)
                       for i, item in enumerate(series))
        if kind == "line":
            plot = ('<c:lineChart><c:grouping val="standard"/><c:varyColors val="0"/>%s'
                    '<c:marker val="1"/><c:axId val="500"/><c:axId val="501"/></c:lineChart>'
                    % body)
        else:
            plot = ('<c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>'
                    '<c:varyColors val="0"/>%s<c:gapWidth val="80"/>%s<c:axId val="500"/>'
                    '<c:axId val="501"/></c:barChart>'
                    % (body, '<c:overlap val="-10"/>' if len(series) > 1 else ""))
        values = [v for item in series for v in item["values"]]
        floor, zoomed = scale(values)
        plot += _axes(floor if zoomed else None, lang, axis_format(series, zoomed))
    unit = str((chart or {}).get("unit") or "")
    title = ('<c:title>%s<c:overlay val="0"/></c:title><c:autoTitleDeleted val="0"/>'
             % _rich(unit, LABEL_SIZE, lang) if unit and kind != "pie"
             else '<c:autoTitleDeleted val="1"/>')
    legend_xml = ('<c:legend><c:legendPos val="b"/><c:overlay val="0"/>%s</c:legend>'
                  % _text_props(AXIS_SIZE, lang)) if legend else ""
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           '<c:chartSpace xmlns:c="%s" xmlns:a="%s" xmlns:r="%s"><c:date1904 val="0"/>'
           '<c:roundedCorners val="0"/><c:chart>%s<c:plotArea><c:layout/>%s</c:plotArea>%s'
           '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
           '<c:spPr><a:noFill/><a:ln><a:noFill/></a:ln></c:spPr>%s</c:chartSpace>'
           % (C, A, R, title, plot, legend_xml, _text_props(AXIS_SIZE, lang)))
    return xml.encode("utf-8")


def describe(chart, title=""):
    """The alternative text of a chart: its title and each value as shown."""
    shape = data(chart)
    if shape is None:
        return ""
    _, categories, series = shape
    parts = []
    for item in series:
        values = ", ".join("%s %s" % (c, d) for c, d in zip(categories, item["display"]))
        parts.append("%s: %s" % (item["name"], values) if item["name"] else values)
    text = "; ".join(parts)
    return "%s: %s" % (title, text) if title else text


def frame(shape_id, rid, box, descr=""):
    """The graphic frame of a slide that shows the chart part `rid` in `box`
    (x, y, cx, cy)."""
    x, y, cx, cy = box
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="Chart %d" descr="%s"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr>'
            '<p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="%d" y="%d"/>'
            '<a:ext cx="%d" cy="%d"/></p:xfrm><a:graphic><a:graphicData uri="%s">'
            '<c:chart xmlns:c="%s" r:id="%s"/></a:graphicData></a:graphic></p:graphicFrame>'
            % (shape_id, shape_id, _text(descr), x, y, cx, cy, C, C, rid))
